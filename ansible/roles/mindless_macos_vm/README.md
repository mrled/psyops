# Dedicated macOS agent VM

The macOS play in `_mindless.yml` targets only `mindless_macos_vm`.
It does not reuse the workstation playbook, splash configuration, Linux container
role, or global SSH-key playbook.
The dedicated guest `naragua-mindless` connects through its Tailnet FQDN;
it is separate from the `naragua` workstation.
This is not a network-isolated container: the workload user can reach whatever the
VM and its existing network/Tailscale policy permit.

## Prerequisites

Prepare the guest locally, with a console/recovery path available:

- Use macOS on Apple hardware under the applicable Apple license terms.
  Provide an automation account with working SSH and root become access.
  Before gathering facts, Python-free `raw` tasks bootstrap Command Line Tools
  (CLT), which supplies the standalone Python used by Ansible.
  If you override `ansible_python_interpreter`, that interpreter must already work.
- Create the workload account (`mindless` by default), with a home directly under
  `/Users`. Do not use root. The workload account may also be the automation
  account; `naragua-mindless` uses `mindless` for both.
  Use zsh as the login shell. No account or password is created here.
  The role grants unrestricted passwordless sudo through a root-owned, mode `0440`
  sudoers drop-in, validates it with `visudo`, and verifies `sudo -n`.
  Initial provisioning can use password-based sudo (`--ask-become-pass`).
- Enable Remote Login and allow the workload and automation accounts to log in.
  The role checks Remote Login; it never enables it, restarts sshd, or changes
  firewall settings. Some macOS versions require Full Disk Access for the
  automation process to query `systemsetup`; grant that locally if necessary.
- Install, start, and authenticate Tailscale yourself. The device must be online
  and carry `tag:mindless` in its status JSON. Authorize that tag in your existing
  tailnet policy. No Tailscale login, daemon changes, or policy edits occur here.
  Override `mindless_macos_vm_tailscale_binary` if its executable is not at the
  default application path.
- Use Homebrew owned and writable by the workload user, or allow its official
  noninteractive installer to bootstrap it on Apple Silicon.
  Root prepares only the dedicated `/opt/homebrew` prefix; the workload account
  creates subdirectories and runs the installer with
  `NONINTERACTIVE=1 HOMEBREW_NO_SUDO=1`.
  Homebrew never runs as root, and bootstrap does not depend on workload sudo.
  Existing Homebrew owned by another account must be repaired manually.
  Provision Intel Homebrew separately: fresh Intel bootstrap is refused before
  changes to `/usr/local`, and existing Intel prefix ownership is left unchanged.
  Linked fresh prefixes and incomplete repositories with `.git` are refused.
- Set the required 1Password token through encrypted variables, never plaintext
  inventory committed to Git. The default reference is
  `vault_1password_service_account_token_mindless_agents | default('')`;
  `mindless_macos_vm_1password_service_account_token` overrides it.

Run from `ansible/` with your normal Vault/become configuration:

```sh
UV_PROJECT_ENVIRONMENT=/tmp/psyops-ansible-checks uv run ansible-playbook _mindless.yml --limit naragua-mindless --ask-become-pass
```

The `naragua-mindless` host variables set `ansible_user: mindless`.
Configure become credentials for that existing account as needed.
The inventory group must contain the guest; `--limit` does not add hosts to it.
Run initial provisioning normally: `--check` does not install missing CLT,
so a fresh VM cannot gather Python-based facts in check mode yet.
Once CLT Python works, account and networking checks can run in `--check` mode;
a missing Homebrew installation cannot be fully inspected without installing it.

## Command Line Tools by default

The role and play require a working standalone CLT Python at
`/Library/Developer/CommandLineTools/usr/bin/python3`.
Bootstrap tests that concrete interpreter, installing CLT if it is missing or
cannot run, and verifies that it runs after installation.
An active developer directory alone does not satisfy this check.
Bootstrap never switches the active developer selection, whether it points to
CLT or a full Xcode installation.
The optional archive installation below deliberately selects its configured Xcode.

The `mindless_macos_vm` inventory group pins `ansible_python_interpreter` to
that standalone CLT path, rather than Apple's `/usr/bin/python3` shim.
The shim can require acceptance of the selected full Xcode's license,
including after Xcode has been moved into place but before license handling
or temporary-directory cleanup can run.
Using standalone CLT Python keeps Ansible available for those tasks.
The separate Xcode setup tasks accept its license as described below.
Bootstrap uses the `softwareupdate` install-on-demand marker and an advertised
Command Line Tools update label, never interactive `xcode-select --install`.
The marker is removed on success or failure; a preexisting marker is not stolen.
If no compatible update is advertised, install compatible CLT locally and retry.

## Optional full Xcode from a local archive

Download an appropriate Xcode `.xip` from Apple yourself,
then copy it onto the **VM**, not the Ansible controller.
Keep its original `Xcode*.xip` filename; no rename or host-variable setup
is needed for automatic discovery. For example:

```sh
scp /path/to/Xcode_16.2.xip 'mindless@naragua-mindless.<tailnet>.ts.net:/Users/Shared/'
```

Replace `<tailnet>` with your Tailnet name, or use the guest's reachable SSH name.
The role recursively searches `/Users/Shared` and the workload user's
`Downloads` directory on the VM (`/Users/mindless/Downloads` by default).
Only regular files matching `Xcode*.xip` are candidates; symlinks are not followed.
It selects the newest **modification time**, not the highest semantic version
or filename. Equal modification times use ascending full-path order.
Override `mindless_macos_vm_xcode_search_paths` to change the searched directories.
With no candidate, no explicit path, and no complete Xcode at the configured app
path, provisioning remains CLT-only and preserves the existing developer selection.
A complete Xcode at the configured path is configured even without an archive.

The default `mindless_macos_vm_xcode_xip: ''` enables discovery.
A nonempty absolute guest-local path overrides it and skips discovery entirely,
even if the filename does not match `Xcode*.xip`. For example:

```yaml
mindless_macos_vm_xcode_xip: /Users/Shared/custom-archive.xip
mindless_macos_vm_xcode_app: /Applications/Xcode.app
mindless_macos_vm_xcode_sha256: '' # Optional expected SHA256 of the .xip.
```

The role automatically accepts an unaccepted Xcode license with
`xcodebuild -license accept` as root. There is no opt-in variable or manual gate;
the operator has authorized license acceptance for these VMs.
Already accepted licenses are left alone.
No downloader, `xcodes` CLI, Apple ID, or Apple credentials are used by the role.

Ensure enough free space on the guest for both the archive and expanded Xcode,
including temporary extraction space under `/Applications`.
The role runs native `/usr/bin/xip --expand` as root,
retaining Apple's signature verification, in a temporary directory there.
An optional SHA256 is checked only before installation.
The archive must expand to the standard `Xcode.app`;
the app is moved to `mindless_macos_vm_xcode_app`,
which must be an app directly under `/Applications`.
The temporary directory is cleaned up on success or failure.
The archive is not deleted by the role.

An existing complete app at that destination is left untouched;
there is no automatic upgrade or replacement.
Incomplete existing apps and linked destinations (including dangling links)
are refused and must be repaired manually.
When full `xcodebuild` already exists, extraction and archive validation are
skipped. The `.xip` may be removed after installation without breaking reruns.
For an existing or newly installed app, the role selects the configured developer
directory, accepts the license if needed, and runs first-launch setup if needed.
This happens before Homebrew, which also refuses to run with an unaccepted
Xcode license. Native archive expansion requires CLT, not Homebrew.
In check mode, new Xcode installation and dependent commands are skipped;
an existing installation can be inspected without performing writes.

No simulators, developer authorization, or developer-group membership are managed.
Xcode signing identities, provisioning profiles, keychain access, TCC approvals,
and GUI automation permissions remain manual operator responsibilities.

## Tools and shell integration

Homebrew uses `/opt/homebrew` on Apple Silicon and `/usr/local` on Intel.
Default formulae include ripgrep, fzf, fd, zoxide, Git, git-delta, jq, wget,
Python, uv, ruff, shellcheck, make, Node, and tmux.
Homebrew's `make` provides GNU make as `gmake` without replacing Apple's make.
The 1Password CLI is installed with `brew install --cask 1password-cli`.
Pi (`@earendil-works/pi-coding-agent`) uses
`npm install --global --ignore-scripts --prefix ~/.local`,
never a root-owned global npm installation.
`mindless_macos_vm_pi_package` accepts only an npm package name
(optionally scoped), not a version specifier, URL, or option;
installed-package detection uses that same name.
Existing tools are not automatically upgraded.
Override `mindless_macos_vm_brew_formulae` only if retaining node for pi.

DHD owns shell initialization and PATH setup, including `.profile` and `.bashrc`.
The macOS play runs `interactive_user` after tool installation,
then refreshes DHD shell detection as the workload user after DHD's dotfile symlinks
are installed. That refresh is opt-in for the shared role
(`interactive_user_run_shdetect`, false by default) and enabled by this play;
it is skipped when DHD is disabled.
The workload account uses zsh as its login shell.
This role adds no shell startup hooks, custom PATH snippet, or `NPM_CONFIG_PREFIX`;
npm inspection and installation use explicit `--prefix` arguments instead.
If further shell customization is needed, use DHD's normal extension mechanism;
this role creates no extension.

For migration, the role removes only the blocks marked
`# BEGIN ANSIBLE mindless macOS paths` / `# END ANSIBLE mindless macOS paths`
from `.zshenv`, `.zprofile`, `.profile`, `.bash_profile`, and `.bashrc`,
and deletes the obsolete `~/.config/mindless/paths.sh` snippet.
It preserves existing symlinks and all content outside those blocks,
and does not create missing startup files.

No global token export or `/etc` shell modification is made.
The user-only `~/.local/bin/op` wrapper reads
`~/.config/mindless/op-service-account-token` only when invoked,
exports it only to that op process, and execs the absolute Homebrew binary.
The token is stored mode `0600` with Ansible `no_log: true` and `diff: false`.
Calling Homebrew's absolute `op` binary bypasses the wrapper intentionally.

## Identity and secret boundaries

Only the workload account's authorized keys are managed, using the existing
`ssh_authorized_keys` role. Its list is **exclusive** and combines:

- `global_personal_ssh_keys` (personal administration),
- `global_mindless_agent_ssh_keys` (agent public identity), and
- `mindless_macos_vm_extra_ssh_keys` (default `[]`).

Other workload authorized keys are removed. Other users' keys are not touched.
When connecting as the workload account, ensure Ansible's key is in the managed
list before applying it, or subsequent SSH connections may fail.
No private SSH keys, key handles, or signing identities are installed.
Agent outbound SSH credentials require separate deliberate provisioning.

The workload user can become root without a password and has full control of the
VM. Any holder of an authorized workload SSH key has that same access.
The token wrapper is environment hygiene, not isolation from code running as that
user. Scope the 1Password service account to only the vaults the agents need.

## Offline verification

From the repository root:

```sh
UV_PROJECT_ENVIRONMENT=/tmp/psyops-ansible-checks uv run --project ansible python -m unittest discover -s ansible/roles/mindless_macos_vm/tests -v
UV_PROJECT_ENVIRONMENT=/tmp/psyops-ansible-checks uv run --project ansible ruff check ansible/roles/mindless_macos_vm/tests
```

Tests exercise CLT bootstrap with fake update tools and interpreters,
including missing or broken Python, post-install verification, marker cleanup,
and preservation of existing developer selections.
They check the standalone Ansible interpreter pin and optional local-XIP task contracts:
verified extraction, cleanup, existing-app protection, and automatic license acceptance.
Local Ansible integration tests exercise recursive archive discovery, regular-file
filtering, modification-time selection, path tiebreaks, and explicit overrides
with temporary files and isolated inventory/configuration, without remote APIs.
They guard against automatic Xcode downloads, credentials, and simulator setup.
They also cover workload key scoping, token handling, Homebrew bootstrap
boundaries, pi/npm setup, passwordless sudo, and shell integration contracts.
Local migration tests preserve DHD symlinks and unrelated startup-file content,
leave missing files absent, remove the obsolete snippet, and verify idempotence.
A temporary fake `dhd-shdetect` checks opt-in execution and the user environment,
without modifying a real DHD checkout.
They do not replace a disposable macOS VM acceptance run:
actual CLT, Xcode archive, and Homebrew installation, Remote Login checks,
and SSH shell startup must be checked on supported guest versions before production use.
