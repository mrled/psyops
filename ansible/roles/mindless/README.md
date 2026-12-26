# mindless

Multiagent programming with `herdr`, in a rootless Fedora container.

## Use

As the host account: `podman exec -it --user mindless mindless zsh`
(substitute your container username).
Keep work under `/workspace/home`, the developer-owned subtree of `mindless-workspace`.
Podman repairs volume ownership and applies private SELinux labels on container creation;
do not mount this volume concurrently in another container with a different SELinux label.
`/etc/mindless/config` is bind-mounted read-only inside
and is the only image build context.
The container's separate machine ID is stored at `/etc/mindless/config/machine-id`
and mounted at `/etc/machine-id` so Herdr identity survives container recreation.

As the host user:

```sh
# Run systemctl in the container
podman exec --user root mindless systemctl...

# Stop the container first, and then the firewall
podman exec --user root mindless systemctl --user stop mindless-firewall

# Start the firewall, then the container
podman exec --user root mindless systemctl --user start mindless
```

After Tailscale enrollment, connect directly using the container's MagicDNS name:

```sh
hc machine add mindless@nullyork-mindless.banded-goblin.ts.net --name mindless
```

## Herdr lifecycle

Herdr supervises its daemon through its native transient systemd user service.
The globally enabled `mindless-herdr-bootstrap.service` runs `hc server start`
on every container boot; transient services do not persist across boots.
The bootstrap remains active after launching but does not supervise or stop the daemon.
Container user managers wait for workspace initialization,
and the developer's linger marker starts its manager without an interactive login.
The image and bootstrap share `HC_SOCKET`, so `podman exec` clients use the same socket.

## 1Password service account token

Set `mindless_1password_service_account_token` to provision a rootless Podman secret.
Quadlet mounts it at `/etc/mindless/secrets/1password-service-account-token`,
owned by the container developer with mode `0400`.
Ansible discovers the UID/GID from the built image;
Podman handles the user-namespace mapping.
Token updates recreate the container.
An empty value omits the mount but retains any stored Podman secret.

The token is supplied through stdin, with secret logs and diffs disabled.
Podman's default secret store is not encrypted; the host account and root are trusted.
The `op` CLI and wrapper are not configured by this role.

## Browsers

The image includes full Firefox and Chromium, plus Xvfb, Openbox,
`xdotool`, and `scrot` for headed browser interaction on a virtual desktop.
No desktop session or remote-desktop listener is started automatically.

As the container developer, start a shell with a virtual display and session bus:

```sh
xvfb-run -a -s '-screen 0 1440x900x24 -nolisten tcp' dbus-run-session -- sh
```

Within that shell:

```sh
openbox &
firefox &  # Or: chromium &
# Drive the desktop with xdotool; capture it with:
scrot /tmp/desktop.png
```

Keep the enclosing shell open while using the desktop.

## SSH keys

The `authorized_keys` file is mounted into the container
and read via an `AuthorizedKeysCommand` in the sshd configuration.
This sidesteps file permissions issues in `StrictMode true`,
and allows Ansible to update the authorized keys directly,
without a copy-on-startup step that would entail restarting the container.

## X11 forwarding

With an X server running on your client, connect with:

```sh
ssh -X mindless@nullyork-mindless.banded-goblin.ts.net
```

Launch GUI applications from that SSH session;
SSH sets `DISPLAY` and manages the X11 authentication cookie.
Agent and tunnel forwarding remain disabled.
Use `-Y` only if you trust the container with full access to your X session.

## Wayland forwarding

The container includes `waypipe`, and SSH permits remote Unix-socket forwarding
(the direction used by `waypipe ssh`).
With `waypipe` installed on your client and a local Wayland session, run:

```sh
waypipe ssh mindless@nullyork-mindless.banded-goblin.ts.net firefox
```

## TCP forwarding

SSH permits local TCP forwarding (`-L` and `-D`),
for example to reach a development server listening on container loopback:

```sh
ssh -N -L 127.0.0.1:8080:127.0.0.1:8080 mindless@nullyork-mindless.banded-goblin.ts.net
```

Remote TCP listeners (`-R`) are disabled.
`PermitListen` applies to TCP listeners, not the Unix sockets used by waypipe.
These SSH restrictions are not a sandbox for users with shell access;
network containment still depends on the container and host firewall.

## Tailscale

Tailscale runs userspace-only; its private identity persists in the volume.
Enroll one time with:

```sh
podman exec --workdir /tmp --user root mindless tailscale up --ssh=false --hostname=nullyork-mindless --advertise-tags=tag:mindless --accept-dns=false --accept-routes=false
```

Manage Tailnet policy through [`_tailscale_policy.yml`](../../_tailscale_policy.yml);
see the [validation and apply workflow](../../readme.markdown#tailnet-policy).
The example below illustrates the isolation model, not a complete replacement policy:
define `tagOwners` for that tag, allow operators **to** it, and nothing **from** it.
(Take care to delete any existing allow-all type rule.)

```json
{
  "groups": {"group:mrladmin": ["mrled@github"]}, // or whatever the Tailscale identity for the account is
  "tagOwners": {"tag:mindless": ["group:mrladmin"]},
  "grants": [
    {"src": ["group:mrladmin"], "dst": ["*"], "ip": ["*"]}
  ]
}
```

## Firewall

Host nftables restricts the host user account.
Allow specific ports with `mindless_tcp_ports` and `mindless_udp_ports` vars;
by default allow http, https, and public Tailscale ports.
Access to hosts on the LAN or the Tailnet are prohibited.
