"""Offline contracts and executable bootstrap tests; no macOS host required."""
import configparser
import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from jinja2 import Environment, StrictUndefined

ROLE = Path(__file__).resolve().parents[1]


class MacVMTests(unittest.TestCase):
    def test_dedicated_guest_inventory(self):
        ansible = ROLE.parents[1]
        inventory = configparser.ConfigParser(allow_no_value=True)
        inventory.read(ansible / 'inventory/static.hosts')
        self.assertIn('naragua-mindless', inventory['mindless_macos_vm'])
        self.assertNotIn('naragua-mindless', inventory['workstation_macos'])
        self.assertNotIn('naragua-mindless', inventory['mindless'])
        host = yaml.safe_load((ansible / 'host_vars/naragua-mindless/main.yml').read_text())
        self.assertEqual(host['ansible_host'], 'naragua-mindless.{{ global_tailscale_tailnet }}')
        self.assertEqual(host['ansible_user'], 'mindless')
        defaults = yaml.safe_load((ROLE / 'defaults/main.yml').read_text())
        self.assertEqual(defaults['mindless_macos_vm_user'], host['ansible_user'])
        main = yaml.safe_load((ROLE / 'tasks/main.yml').read_text())
        requirements = main[0]['ansible.builtin.assert']['that']
        self.assertFalse(any('ansible_user' in requirement for requirement in requirements))

    def test_macos_play_uses_workload_identity_without_duplicate_key_management(self):
        plays = yaml.safe_load((ROLE.parents[1] / '_mindless.yml').read_text())
        play = next(p for p in plays if p['hosts'] == 'mindless_macos_vm')
        self.assertNotIn('mindless_host_user', str(play))
        self.assertNotIn('mindless_ssh_authorized_keys', str(play))
        self.assertEqual([r['role'] for r in play['roles']],
                         ['mindless_macos_vm', 'interactive_user'])
        interactive = play['roles'][1]
        self.assertEqual(interactive['vars']['interactive_user_list'],
                         [{'name': '{{ mindless_macos_vm_user }}'}])

    def test_interactive_home_lookup_supports_macos_and_linux(self):
        tasks = yaml.safe_load((ROLE.parent / 'interactive_user/tasks/user.yml').read_text())
        getent = next(t for t in tasks if 'ansible.builtin.getent' in t)
        self.assertEqual(getent['when'], "ansible_facts.system != 'Darwin'")
        mac = next(t for t in tasks if t['name'] == 'Look up macOS user home')
        self.assertEqual(mac['when'], "ansible_facts.system == 'Darwin'")
        self.assertFalse(mac['changed_when'])
        self.assertFalse(mac['check_mode'])
        self.assertEqual(mac['ansible.builtin.command']['argv'][0],
                         '{{ ansible_facts.python.executable }}')
        home = next(t['ansible.builtin.set_fact']['interactive_user_home']
                    for t in tasks if t['name'] == 'Set home fact')
        template = Environment(undefined=StrictUndefined).from_string(home)
        self.assertEqual(template.render(
            ansible_facts={'system': 'Darwin'},
            interactive_user_macos_home={'stdout': '/Users/mindless\n'},
        ), '/Users/mindless')
        self.assertEqual(template.render(
            ansible_facts={'system': 'Linux'}, interactive_user={'name': 'mindless'},
            getent_passwd={'mindless': ['x', '1000', '1000', '', '/workspace/home', '/bin/zsh']},
        ), '/workspace/home')

    def test_python_free_bootstrap_precedes_fact_gathering(self):
        plays = yaml.safe_load((ROLE.parents[1] / '_mindless.yml').read_text())
        play = next(p for p in plays if p['hosts'] == 'mindless_macos_vm')
        self.assertFalse(play['gather_facts'])
        bootstrap, facts = play['pre_tasks']
        self.assertIn('ansible.builtin.raw', bootstrap)
        self.assertIn('/roles/mindless_macos_vm/files/install-clt',
                      bootstrap['ansible.builtin.raw'])
        self.assertIn('ansible.builtin.setup', facts)
        for task in (bootstrap, facts):
            self.assertIn('always', task['tags'])
        # Raw bootstrap must not mutate the host during --check.
        self.assertNotEqual(bootstrap.get('check_mode'), False)

    def test_ansible_uses_standalone_clt_python_not_apple_shim(self):
        group = yaml.safe_load((ROLE.parents[1] / 'group_vars/mindless_macos_vm.yml').read_text())
        self.assertEqual(group['ansible_python_interpreter'],
                         '/Library/Developer/CommandLineTools/usr/bin/python3')
        self.assertNotEqual(group['ansible_python_interpreter'], '/usr/bin/python3')

    def prepare_clt_bootstrap(self, root, developer='', install_exit=0, python_exit=0):
        """Fake Apple tools without depending on the controller's developer tools."""
        (root / 'selection').write_text(developer)
        (root / 'xcode-select').write_text(
            '#!/bin/sh\nset -eu\n'
            'printf "%s\\n" "$@" >> "$SELECT_LOG"\n'
            'if test "$#" = 1 && test "$1" = --print-path; then\n'
            '  test -s "$SELECTION" || exit 1\n'
            '  cat "$SELECTION"\nelse\n'
            '  printf "%s\\n" "$*" > "$SELECTION"\n  exit 1\nfi\n'
        )
        installed_python = '#!/bin/sh\ntouch "$PYTHON_LOG"\n' + f'exit {python_exit}\n'
        (root / 'softwareupdate').write_text(
            '#!/bin/sh\nset -eu\n'
            'if test "$1" = --list; then\n'
            '  printf "* Label: Command Line Tools for Xcode-16.2\\n"\n'
            'else\n  printf "%s\\n" "$@" > "$UPDATE_LOG"\n'
            f'  test {install_exit} = 0 || exit {install_exit}\n'
            f'  printf %s {shlex.quote(installed_python)} > "$CLT_PYTHON"\n'
            '  chmod +x "$CLT_PYTHON"\nfi\n'
        )
        for name in ('xcode-select', 'softwareupdate'):
            (root / name).chmod(0o755)
        return dict(os.environ, PATH=f'{root}:/usr/bin:/bin',
                    SELECTION=str(root / 'selection'), SELECT_LOG=str(root / 'select.log'),
                    UPDATE_LOG=str(root / 'update.log'), CLT_PYTHON=str(root / 'python3'),
                    PYTHON_LOG=str(root / 'python.log'))

    def run_clt_bootstrap(self, root, env):
        return subprocess.run(
            ['sh', str(ROLE / 'files/install-clt'), str(root / 'marker'),
             str(root / 'python3')],
            env=env, capture_output=True, text=True,
        )

    def assert_developer_selection_unchanged(self, root, developer):
        self.assertEqual((root / 'selection').read_text(), developer)
        log = root / 'select.log'
        if log.exists():
            self.assertTrue(all(line == '--print-path' for line in log.read_text().splitlines()))

    def test_clt_bootstrap_installs_without_usable_python_despite_developer_selection(self):
        for developer in ('', '/Library/Developer/CommandLineTools',
                          '/Applications/Xcode.app/Contents/Developer'):
            for broken in (False, True):
                with self.subTest(developer=developer, broken=broken), \
                        tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    env = self.prepare_clt_bootstrap(root, developer)
                    if broken:
                        (root / 'python3').write_text('#!/bin/sh\nexit 69\n')
                        (root / 'python3').chmod(0o755)
                    result = self.run_clt_bootstrap(root, env)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertFalse((root / 'marker').exists())
                    self.assertEqual((root / 'update.log').read_text().splitlines(),
                                     ['--install', 'Command Line Tools for Xcode-16.2',
                                      '--verbose'])
                    self.assertTrue((root / 'python.log').exists(),
                                    'Installed Python must be called before bootstrap succeeds')
                    self.assert_developer_selection_unchanged(root, developer)

    def test_clt_failure_cleans_marker(self):
        for install_exit, python_exit in ((1, 0), (0, 69)):
            with self.subTest(install_exit=install_exit, python_exit=python_exit), \
                    tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                env = self.prepare_clt_bootstrap(root, install_exit=install_exit,
                                                 python_exit=python_exit)
                result = self.run_clt_bootstrap(root, env)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue((root / 'update.log').exists())
                self.assertFalse((root / 'marker').exists())

    def test_clt_bootstrap_refuses_another_installers_marker(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = self.prepare_clt_bootstrap(root)
            marker = root / 'marker'
            marker.write_text('another installer owns this marker')
            result = self.run_clt_bootstrap(root, env)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(marker.read_text(), 'another installer owns this marker')
            self.assertFalse((root / 'update.log').exists())

    def test_working_clt_python_skips_install_and_preserves_selection_and_marker(self):
        for developer in ('/Library/Developer/CommandLineTools',
                          '/Applications/Xcode.app/Contents/Developer'):
            with self.subTest(developer=developer), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                env = self.prepare_clt_bootstrap(root, developer)
                (root / 'python3').write_text('#!/bin/sh\nexit 0\n')
                (root / 'python3').chmod(0o755)
                marker = root / 'marker'
                marker.write_text('another installer owns this marker')
                result = self.run_clt_bootstrap(root, env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse((root / 'update.log').exists())
                self.assertEqual(marker.read_text(), 'another installer owns this marker')
                self.assert_developer_selection_unchanged(root, developer)

    def test_op_wrapper_loads_token_only_on_invocation_and_preserves_arguments(self):
        with tempfile.TemporaryDirectory(prefix="mac vm ") as temp:
            root = Path(temp)
            token = root / ".config/mindless/op-service-account-token"
            token.parent.mkdir(parents=True)
            token.write_text("test-service-token")
            brew = root / "brew"
            (brew / "bin").mkdir(parents=True)
            real_op = brew / "bin/op"
            real_op.write_text(
                '#!/bin/sh\nset -eu\nprintf "%s\\n" "$OP_SERVICE_ACCOUNT_TOKEN" "$@"\n'
            )
            real_op.chmod(0o755)
            env = Environment()
            env.filters["quote"] = shlex.quote
            wrapper = root / "wrapper"
            wrapper.write_text(env.from_string((ROLE / "templates/op.j2").read_text()).render(
                mindless_macos_vm_home=str(root), mindless_macos_vm_brew_prefix=str(brew),
            ))
            result = subprocess.run(["sh", str(wrapper), "read", "a b"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), ["test-service-token", "read", "a b"])
            token.unlink()
            missing = subprocess.run(["sh", str(wrapper)], capture_output=True)
            self.assertNotEqual(missing.returncode, 0)

    def run_local_tasks(self, root, tasks, variables):
        """Execute real modules without repository inventory, Vault, or remote hosts."""
        config = root / 'ansible.cfg'
        config.write_text('[defaults]\ninventory = inventory\nretry_files_enabled = False\n')
        inventory = root / 'inventory'
        inventory.write_text('localhost ansible_connection=local\n')
        playbook = root / 'playbook.yml'
        playbook.write_text(yaml.safe_dump([{
            'hosts': 'localhost', 'gather_facts': False,
            'vars': {'ansible_python_interpreter': sys.executable,
                     'ansible_user': getpass.getuser(), **variables},
            'tasks': tasks,
        }]))
        env = {key: value for key, value in os.environ.items()
               if not key.startswith('ANSIBLE_')}
        env.update(ANSIBLE_CONFIG=str(config), ANSIBLE_NOCOLOR='1',
                   ANSIBLE_LOCAL_TEMP=str(root / 'controller-tmp'),
                   ANSIBLE_REMOTE_TEMP=str(root / 'module-tmp'))
        result = subprocess.run(
            ['ansible-playbook', '-i', str(inventory), str(playbook)],
            cwd=root, env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_shell_migration_preserves_dhd_links_and_unrelated_content(self):
        tasks = yaml.safe_load((ROLE / 'tasks/tools.yml').read_text())
        wrapper = next(t for t in tasks if t['name'] == 'Install on-demand op token wrapper')
        migration = tasks[tasks.index(wrapper) + 1:]
        self.assertIn('Remove obsolete mindless shell startup hooks',
                      [t['name'] for t in migration])
        self.assertIn('Remove obsolete mindless environment snippet',
                      [t['name'] for t in migration])
        with tempfile.TemporaryDirectory(prefix='shell migration ') as temp:
            root = Path(temp)
            home = root / 'home'
            dhd = home / '.dhd/hbase'
            dhd.mkdir(parents=True)
            before, after = '# unrelated before\n', '# unrelated after\n'
            block = ('# BEGIN ANSIBLE mindless macOS paths\n'
                     '. "$HOME/.config/mindless/paths.sh"\n'
                     '# END ANSIBLE mindless macOS paths\n')
            targets = []
            for name in ('.profile', '.bashrc'):
                target = dhd / name
                target.write_text(before + block + after)
                target.chmod(0o640)
                (home / name).symlink_to(target)
                targets.append(target)
            zshenv = home / '.zshenv'
            zshenv.write_text(before + block + after)
            zshenv.chmod(0o640)
            snippet = home / '.config/mindless/paths.sh'
            snippet.parent.mkdir(parents=True)
            snippet.write_text('obsolete snippet\n')
            variables = {'mindless_macos_vm_home': str(home)}
            self.run_local_tasks(root, migration, variables)
            for name, target in zip(('.profile', '.bashrc'), targets, strict=True):
                self.assertTrue((home / name).is_symlink())
                self.assertEqual((home / name).readlink(), target)
            for target in [*targets, zshenv]:
                self.assertEqual(target.read_text(), before + after)
                self.assertEqual(target.stat().st_mode & 0o777, 0o640)
            for name in ('.zprofile', '.bash_profile'):
                self.assertFalse(os.path.lexists(home / name))
            self.assertFalse(snippet.exists())
            output = self.run_local_tasks(root, migration, variables)
            self.assertRegex(output, r'changed=0\s')

    def test_shdetect_optin_and_user_environment_contract(self):
        role = ROLE.parent / 'interactive_user'
        defaults = yaml.safe_load((role / 'defaults/main.yml').read_text())
        self.assertIs(defaults['interactive_user_run_shdetect'], False)
        tasks = yaml.safe_load((role / 'tasks/user.yml').read_text())
        detect = next(t for t in tasks if t['name'] == 'Refresh DHD shell detection')
        clone = next(t for t in tasks if t['name'] == 'Clone dhd repo')
        links = next(t for t in tasks if t['name'] == 'Symlink dotfiles from dhd')
        self.assertLess(tasks.index(clone), tasks.index(links))
        self.assertLess(tasks.index(links), tasks.index(detect))
        self.assertTrue(detect['become'])
        self.assertEqual(detect['become_user'], '{{ interactive_user.name }}')
        self.assertEqual(detect['ansible.builtin.command']['argv'],
                         ['{{ interactive_user_home }}/.dhd/opt/bin/dhd-shdetect'])
        self.assertEqual(detect['environment'], {
            'HOME': '{{ interactive_user_home }}',
            'DHD': '{{ interactive_user_home }}/.dhd',
            'PATH': '{{ interactive_user_home }}/.dhd/opt/bin:{{ ansible_env.PATH }}',
        })
        self.assertEqual(detect['when'], [
            'not interactive_user_disable_dhd', 'interactive_user_run_shdetect | bool',
        ])
        plays = yaml.safe_load((ROLE.parents[1] / '_mindless.yml').read_text())
        mac = next(p for p in plays if p['hosts'] == 'mindless_macos_vm')
        interactive = next(r for r in mac['roles'] if r['role'] == 'interactive_user')
        self.assertIs(interactive['vars']['interactive_user_run_shdetect'], True)

    def test_shdetect_runs_fake_command_only_when_enabled(self):
        tasks = yaml.safe_load((ROLE.parent / 'interactive_user/tasks/user.yml').read_text())
        detect = next(t for t in tasks if t['name'] == 'Refresh DHD shell detection')
        with tempfile.TemporaryDirectory(prefix='dhd detection ') as temp:
            root = Path(temp)
            home = root / 'home'
            command = home / '.dhd/opt/bin/dhd-shdetect'
            command.parent.mkdir(parents=True)
            cache = home / 'detection.json'
            command.write_text(
                f'#!{sys.executable}\n'
                'import json, os\n'
                'from pathlib import Path\n'
                'data = {key: os.environ[key] for key in ("HOME", "DHD", "PATH")}\n'
                'data["uid"] = os.getuid()\n'
                'Path(os.environ["HOME"], "detection.json").write_text(json.dumps(data))\n'
            )
            command.chmod(0o755)
            for disabled, optin in ((False, False), (True, True), (False, True)):
                with self.subTest(disabled=disabled, optin=optin):
                    self.run_local_tasks(root, [detect], {
                        'interactive_user': {'name': getpass.getuser()},
                        'interactive_user_home': str(home),
                        'interactive_user_disable_dhd': disabled,
                        'interactive_user_run_shdetect': optin,
                        'ansible_env': {'PATH': os.environ['PATH']},
                    })
                    self.assertEqual(cache.exists(), not disabled and optin)
            self.assertEqual(json.loads(cache.read_text()), {
                'HOME': str(home), 'DHD': str(home / '.dhd'),
                'PATH': f'{command.parent}:{os.environ["PATH"]}', 'uid': os.getuid(),
            })

    def test_homebrew_bootstrap_is_root_prepared_but_user_installed(self):
        tasks = yaml.safe_load((ROLE / "tasks/tools.yml").read_text())
        by_name = {task["name"]: task for task in tasks}
        guard = by_name["Require supported fresh Homebrew prefix"]
        self.assertIn("not mindless_macos_vm_brew.stat.exists", guard["when"])
        self.assertIn("/opt/homebrew", str(guard["ansible.builtin.assert"]["that"]))
        prepare = by_name["Prepare fresh dedicated Homebrew prefix"]
        self.assertTrue(prepare["become"])
        self.assertEqual(prepare["become_user"], "root")
        self.assertIn("not mindless_macos_vm_brew.stat.exists", prepare["when"])
        directory = prepare["ansible.builtin.file"]
        self.assertEqual(directory["owner"], "{{ mindless_macos_vm_user }}")
        self.assertEqual(directory["mode"], "0755")
        self.assertFalse(directory.get("recurse", False))
        install = by_name["Install Homebrew as workload account"]
        self.assertEqual(install["become_user"], "{{ mindless_macos_vm_user }}")
        self.assertEqual(install["environment"]["NONINTERACTIVE"], "1")
        self.assertEqual(install["environment"]["HOMEBREW_NO_SUDO"], "1")
        self.assertEqual(install["environment"]["USER"], "{{ mindless_macos_vm_user }}")
        self.assertLess(tasks.index(guard), tasks.index(prepare))
        self.assertLess(tasks.index(prepare), tasks.index(install))
        env = Environment()
        supported = env.compile_expression(guard["ansible.builtin.assert"]["that"])
        self.assertTrue(supported(mindless_macos_vm_brew_prefix="/opt/homebrew"))
        self.assertFalse(supported(mindless_macos_vm_brew_prefix="/usr/local"))
        fresh = env.compile_expression(prepare["when"])
        self.assertFalse(fresh(mindless_macos_vm_brew={"stat": {"exists": True}}))
        self.assertTrue(fresh(mindless_macos_vm_brew={"stat": {"exists": False}}))
        refuse = by_name["Refuse linked prefixes and incomplete existing repositories"]
        self.assertIn("islnk", str(refuse["ansible.builtin.assert"]["that"]))
        self.assertIn("results[1].stat.exists", str(refuse["ansible.builtin.assert"]["that"]))

    def test_npm_directories_exist_before_package_inspection(self):
        tasks = yaml.safe_load((ROLE / 'tasks/tools.yml').read_text())
        directories = next(t for t in tasks if t['name'] == 'Create workload-only directories')
        self.assertTrue({'.local', '.local/lib', '.local/lib/node_modules'}
                        .issubset(directories['loop']))
        self.assertEqual(directories['ansible.builtin.file']['owner'],
                         '{{ mindless_macos_vm_user }}')
        self.assertEqual(directories['ansible.builtin.file']['state'], 'directory')
        tools = next(t for t in tasks if t['name'] == 'Install tools with workload ownership')
        self.assertLess(tasks.index(directories), tasks.index(tools))
        inspection = next(t for t in tools['block']
                          if t['name'] == 'Inspect user-prefix npm packages')
        self.assertEqual(inspection['failed_when'], 'mindless_macos_vm_npm.rc not in [0, 1]')

    @unittest.skipUnless(shutil.which('npm'), 'npm unavailable')
    def test_npm_list_on_fresh_prepared_prefix(self):
        tasks = yaml.safe_load((ROLE / 'tasks/tools.yml').read_text())
        directories = next(t for t in tasks if t['name'] == 'Create workload-only directories')
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            for relative in directories['loop']:
                (home / relative).mkdir(parents=True, exist_ok=True)
            result = subprocess.run(
                [shutil.which('npm'), 'list', '--global', '--prefix', str(home / '.local'),
                 '--depth=0', '--json'],
                env=dict(os.environ, HOME=str(home), NPM_CONFIG_CACHE=str(home / '.npm'),
                         NPM_CONFIG_USERCONFIG=str(home / 'npmrc'),
                         NPM_CONFIG_GLOBALCONFIG=str(home / 'global-npmrc'),
                         NPM_CONFIG_UPDATE_NOTIFIER='false'),
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            installed = json.loads(result.stdout)
            self.assertNotIn('error', installed)
            self.assertEqual(installed.get('dependencies', {}), {})

    def test_pi_package_identity_and_agent_tools(self):
        defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
        self.assertEqual(defaults["mindless_macos_vm_pi_package"],
                         "@earendil-works/pi-coding-agent")
        self.assertTrue({"git-delta", "zoxide", "wget", "python", "uv", "ruff",
                         "shellcheck", "make", "node"}.issubset(
                             defaults["mindless_macos_vm_brew_formulae"]))
        tasks = yaml.safe_load((ROLE / "tasks/tools.yml").read_text())
        block = next(t["block"] for t in tasks
                     if t["name"] == "Install tools with workload ownership")
        install = next(t for t in block if t["name"] == "Install pi into workload user npm prefix")
        self.assertIn("--ignore-scripts", install["ansible.builtin.command"]["argv"])
        condition = " ".join(install["when"])
        self.assertIn("mindless_macos_vm_pi_package not in", condition)
        self.assertNotIn("@mariozechner", condition)
        env = Environment()
        env.filters["from_json"] = json.loads
        missing = env.compile_expression(install["when"][1])
        for package in (defaults["mindless_macos_vm_pi_package"], "@example/custom-agent",
                        "custom-agent"):
            with self.subTest(package=package):
                self.assertFalse(missing(
                    mindless_macos_vm_pi_package=package,
                    mindless_macos_vm_npm={"stdout": f'{{"dependencies": {{"{package}": {{}}}}}}'},
                ))
                self.assertTrue(missing(
                    mindless_macos_vm_pi_package=package,
                    mindless_macos_vm_npm={"stdout": '{}'},
                ))
        main = yaml.safe_load((ROLE / "tasks/main.yml").read_text())
        self.assertIn("mindless_macos_vm_pi_package is match", str(main[0]))

    def test_workload_passwordless_sudo(self):
        tasks = yaml.safe_load((ROLE / 'tasks/sudo.yml').read_text())
        rule = next(t['ansible.builtin.copy'] for t in tasks if 'ansible.builtin.copy' in t)
        self.assertEqual(rule['dest'], '/private/etc/sudoers.d/zz-mindless-macos-vm')
        self.assertEqual(rule['content'], '{{ mindless_macos_vm_user }} ALL=(ALL) NOPASSWD: ALL\n')
        self.assertEqual(rule['owner'], 'root')
        self.assertEqual(rule['group'], 'wheel')
        self.assertEqual(rule['mode'], '0440')
        self.assertEqual(rule['validate'], '/usr/sbin/visudo -cf %s')
        include = next(t['ansible.builtin.lineinfile'] for t in tasks
                       if 'ansible.builtin.lineinfile' in t)
        self.assertEqual(include['line'], '#includedir /private/etc/sudoers.d')
        self.assertEqual(include['validate'], '/usr/sbin/visudo -cf %s')
        probe = next(t for t in tasks if t.get('become_user'))
        self.assertEqual(probe['become_user'], '{{ mindless_macos_vm_user }}')
        self.assertEqual(probe['ansible.builtin.command'], '/usr/bin/sudo -n /usr/bin/true')
        main = yaml.safe_load((ROLE / 'tasks/main.yml').read_text())
        imports = [t['ansible.builtin.import_tasks'] for t in main
                   if 'ansible.builtin.import_tasks' in t]
        self.assertLess(imports.index('sudo.yml'), imports.index('tools.yml'))

    def test_role_defaults_to_clt_without_downloaders_or_simulators(self):
        defaults = yaml.safe_load((ROLE / 'defaults/main.yml').read_text())
        self.assertEqual(defaults['mindless_macos_vm_xcode_xip'], '')
        self.assertEqual(defaults['mindless_macos_vm_xcode_app'], '/Applications/Xcode.app')
        self.assertEqual(defaults['mindless_macos_vm_xcode_sha256'], '')
        self.assertNotIn('mindless_macos_vm_accept_xcode_license', defaults)
        for path in (ROLE / 'tasks').glob('*.yml'):
            for forbidden in ('xcodes install', 'xcodesorg/made/xcodes', 'DevToolsSecurity',
                              'XCODES_USERNAME', 'XCODES_PASSWORD', '_developer',
                              'downloadPlatform', 'simctl', 'xcode_download.yml'):
                self.assertNotIn(forbidden, path.read_text())
        self.assertNotIn('mindless_macos_vm_simulator_platforms', defaults)
        self.assertNotIn('mindless_macos_vm_enable_developer_tools', defaults)

    def test_xcode_discovery_defaults_and_optional_install_condition(self):
        defaults = yaml.safe_load((ROLE / 'defaults/main.yml').read_text())
        self.assertEqual(defaults['mindless_macos_vm_xcode_search_paths'],
                         ['/Users/Shared', '{{ mindless_macos_vm_home }}/Downloads'])
        tasks = yaml.safe_load((ROLE / 'tasks/main.yml').read_text())
        discover = next(t for t in tasks
                        if t.get('ansible.builtin.import_tasks') == 'xcode_discover.yml')
        install = next(t for t in tasks
                       if t.get('ansible.builtin.import_tasks') == 'xcode_xip.yml')
        self.assertNotIn('when', discover)
        self.assertLess(tasks.index(discover), tasks.index(install))
        tools = next(t for t in tasks
                     if t.get('ansible.builtin.import_tasks') == 'tools.yml')
        probe = next(t for t in tasks if t.get('register') == 'mindless_macos_vm_existing_xcode')
        self.assertEqual(probe['ansible.builtin.stat']['path'],
                         '{{ mindless_macos_vm_xcode_app }}/Contents/Developer/usr/bin/xcodebuild')
        self.assertLess(tasks.index(probe), tasks.index(install))
        self.assertLess(tasks.index(install), tasks.index(tools))
        condition = Environment().compile_expression(install['when'])
        for archive, exists, expected in (
            ('', False, False),
            ('', True, True),
            ('/tmp/Xcode.xip', False, True),
            ('/tmp/Xcode.xip', True, True),
        ):
            with self.subTest(archive=archive, existing_xcode=exists):
                self.assertEqual(condition(
                    mindless_macos_vm_selected_xcode_xip=archive,
                    mindless_macos_vm_existing_xcode={'stat': {'exists': exists}},
                ), expected)

    def run_xcode_discovery(self, root, paths, expected, override=''):
        """Run only discovery with local files, isolated from repository inventory/Vault."""
        config = root / 'ansible.cfg'
        config.write_text('[defaults]\ninventory = inventory\n'
                          'retry_files_enabled = False\n')
        (root / 'inventory').write_text('localhost ansible_connection=local\n')
        assertions = ['mindless_macos_vm_selected_xcode_xip == expected_xip']
        if override:
            assertions.append('mindless_macos_vm_xcode_archives is skipped')
        play = [{
            'name': 'Exercise guest-local archive discovery',
            'hosts': 'localhost',
            'gather_facts': False,
            'vars': {
                **yaml.safe_load((ROLE / 'defaults/main.yml').read_text()),
                'ansible_python_interpreter': shutil.which('python'),
                'mindless_macos_vm_xcode_search_paths': [str(path) for path in paths],
                'mindless_macos_vm_xcode_xip': override,
                'expected_xip': str(expected),
            },
            'tasks': [
                {'ansible.builtin.import_tasks': str(ROLE / 'tasks/xcode_discover.yml')},
                {'ansible.builtin.assert': {'that': assertions}},
            ],
        }]
        playbook = root / 'playbook.yml'
        playbook.write_text(yaml.safe_dump(play))
        env = {key: value for key, value in os.environ.items()
               if not key.startswith('ANSIBLE_')}
        env.update(ANSIBLE_CONFIG=str(config), ANSIBLE_NOCOLOR='1',
                   ANSIBLE_LOCAL_TEMP=str(root / 'controller-tmp'),
                   ANSIBLE_REMOTE_TEMP=str(root / 'module-tmp'))
        result = subprocess.run(
            ['ansible-playbook', '-i', str(root / 'inventory'), str(playbook)],
            cwd=root, env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_xcode_discovery_no_regular_matching_candidates(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shared = root / 'Shared'
            shared.mkdir()
            (shared / 'Xcode_directory.xip').mkdir()
            (shared / 'other.xip').write_text('not an Xcode archive')
            (shared / 'Xcode.zip').write_text('wrong extension')
            (shared / 'Xcode_link.xip').symlink_to(shared / 'other.xip')
            self.run_xcode_discovery(root, [shared], '')

    def test_xcode_discovery_newest_mtime_not_filename_or_version(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shared, downloads = root / 'Shared', root / 'workload/Downloads'
            shared.mkdir()
            downloads.mkdir(parents=True)
            old = shared / 'Xcode_99.xip'
            old.write_text('older modification time, higher filename version')
            nested = downloads / 'nested'
            nested.mkdir()
            newest = nested / 'Xcode_1.xip'
            newest.write_text('newest modification time, lower filename version')
            os.utime(old, (1000, 1000))
            os.utime(newest, (2000, 2000))
            self.run_xcode_discovery(root, [shared, downloads], newest)

    def test_xcode_discovery_tied_mtime_uses_ascending_path(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first, last = root / 'a', root / 'z'
            for directory in (first, last):
                directory.mkdir()
                archive = directory / 'Xcode.xip'
                archive.write_text('same modification time')
                os.utime(archive, (1000, 1000))
            self.run_xcode_discovery(root, [last, first], first / 'Xcode.xip')

    def test_xcode_discovery_explicit_override_skips_find(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shared = root / 'Shared'
            shared.mkdir()
            (shared / 'Xcode_new.xip').write_text('must not be discovered')
            explicit = str(root / 'elsewhere/Custom archive.xip')
            self.run_xcode_discovery(root, [shared], explicit, override=explicit)

    def test_xcode_paths_are_guest_absolute_and_apps_directly_under_applications(self):
        tasks = yaml.safe_load((ROLE / 'tasks/xcode_xip.yml').read_text())
        env = Environment()
        env.tests['match'] = lambda value, pattern: bool(re.match(pattern, value))
        checks = [env.compile_expression(expression)
                  for expression in tasks[0]['ansible.builtin.assert']['that']]
        for xip, app, expected in [
            ('/Users/Shared/Xcode.xip', '/Applications/Xcode.app', True),
            ('', '/Applications/Xcode.app', True),
            ('/Users/Shared/Xcode 16.xip', '/Applications/Xcode 16.app', True),
            ('relative.xip', '/Applications/Xcode.app', False),
            ('https://example.com/Xcode.xip', '/Applications/Xcode.app', False),
            ('/Users/Shared/Xcode.zip', '/Applications/Xcode.app', False),
            ('/Users/Shared/Xcode.xip', '/tmp/Xcode.app', False),
            ('/Users/Shared/Xcode.xip', '/Applications/nested/Xcode.app', False),
        ]:
            self.assertEqual(all(check(mindless_macos_vm_selected_xcode_xip=xip,
                                       mindless_macos_vm_xcode_app=app) for check in checks),
                             expected)

    def test_xip_install_is_local_verified_root_and_always_cleaned(self):
        tasks = yaml.safe_load((ROLE / 'tasks/xcode_xip.yml').read_text())
        by_name = {task['name']: task for task in tasks}
        install = by_name['Install missing Xcode from guest-local archive']
        self.assertTrue(install['become'])
        self.assertEqual(install['become_user'], 'root')
        self.assertIn('not ansible_check_mode', install['when'])
        self.assertIn('not mindless_macos_vm_xcode_build.stat.exists', install['when'])
        block = {t['name']: t for t in install['block']}
        archive = block['Inspect guest-local Xcode archive']['ansible.builtin.stat']
        self.assertEqual(archive['path'], '{{ mindless_macos_vm_selected_xcode_xip }}')
        self.assertEqual(archive['checksum_algorithm'], 'sha256')
        self.assertIn('mindless_macos_vm_xcode_sha256', str(archive['get_checksum']))
        self.assertIn('checksum', str(block['Require usable archive and optional digest']))
        expand = block['Expand Xcode with Apple signature verification']
        self.assertEqual(expand['ansible.builtin.command']['argv'],
                         ['/usr/bin/xip', '--expand', '{{ mindless_macos_vm_selected_xcode_xip }}'])
        self.assertEqual(expand['ansible.builtin.command']['chdir'],
                         '{{ mindless_macos_vm_xcode_temp.path }}')
        self.assertEqual(block['Create temporary Xcode expansion directory']
                         ['ansible.builtin.tempfile']['path'], '/Applications')
        self.assertEqual(block['Move verified Xcode into place']['ansible.builtin.command']['argv'],
                         ['/bin/mv', '{{ mindless_macos_vm_xcode_temp.path }}/Xcode.app',
                          '{{ mindless_macos_vm_xcode_app }}'])
        self.assertEqual(install['always'][0]['ansible.builtin.file']['state'], 'absent')
        for task in tasks + install['block']:
            self.assertNotIn('ansible.builtin.shell', task)
            self.assertNotIn('ansible.builtin.get_url', task)
        self.assertFalse(any('ansible.builtin.stat' in t and
                             t['ansible.builtin.stat'].get('path') ==
                             '{{ mindless_macos_vm_selected_xcode_xip }}' for t in tasks))

    def test_xcode_refuses_partial_apps_and_accepts_license_automatically(self):
        tasks = yaml.safe_load((ROLE / 'tasks/xcode_xip.yml').read_text())
        by_name = {task['name']: task for task in tasks}
        guard = by_name['Refuse existing incomplete or linked Xcode destination']
        safe = Environment().compile_expression(guard['ansible.builtin.assert']['that'])
        for app, build, expected in [
            ({'exists': False}, {'exists': False}, True),
            ({'exists': True, 'isdir': True, 'islnk': False},
             {'exists': True, 'isreg': True, 'executable': True}, True),
            ({'exists': True, 'isdir': True, 'islnk': False}, {'exists': False}, False),
            ({'exists': True, 'islnk': True}, {'exists': False}, False),
        ]:
            self.assertEqual(safe(mindless_macos_vm_xcode_destination={'stat': app},
                                  mindless_macos_vm_xcode_build={'stat': build}), expected)
        configure = by_name['Configure available full Xcode']
        self.assertIn('mindless_macos_vm_xcode_build.stat.exists or not ansible_check_mode',
                      configure['when'])
        nested = {t['name']: t for t in configure['block']}
        selection = nested['Read selected developer directory']
        self.assertEqual(selection['failed_when'],
                         'mindless_macos_vm_xcode_selection.rc not in [0, 2]')
        self.assertNotIn('environment', configure)
        self.assertNotIn('environment', selection)
        for name in ('Select configured Xcode developer directory',
                     'Accept Xcode license',
                     'Complete Xcode first-launch setup'):
            self.assertNotEqual(nested[name].get('check_mode'), False)
        for name in ('Read selected developer directory', 'Check Xcode license status',
                     'Check Xcode first-launch status'):
            self.assertFalse(nested[name]['check_mode'])
            self.assertFalse(nested[name]['changed_when'])
        self.assertNotIn('Require explicit consent for an unaccepted Xcode license', nested)
        accept = nested['Accept Xcode license']
        self.assertEqual(accept['when'], 'mindless_macos_vm_xcode_license.rc != 0')
        needed = Environment().compile_expression(accept['when'])
        self.assertTrue(needed(mindless_macos_vm_xcode_license={'rc': 69}))
        self.assertFalse(needed(mindless_macos_vm_xcode_license={'rc': 0}))
        self.assertNotIn('mindless_macos_vm_accept_xcode_license',
                         (ROLE / 'tasks/xcode_xip.yml').read_text())
        self.assertEqual(accept['ansible.builtin.command']['argv'][-2:], ['-license', 'accept'])
        self.assertEqual(nested['Complete Xcode first-launch setup']
                         ['ansible.builtin.command']['argv'][-1], '-runFirstLaunch')

    def test_security_contracts(self):
        tasks = []
        for path in (ROLE / "tasks").glob("*.yml"):
            tasks.extend(yaml.safe_load(path.read_text()))
        token = next(t for t in tasks if t.get("name") == "Store workload service account token")
        self.assertTrue(token["no_log"])
        self.assertFalse(token["diff"])
        self.assertEqual(token["ansible.builtin.copy"]["mode"], "0600")
        keys = next(t for t in tasks if "ansible.builtin.include_role" in t)
        self.assertEqual(keys["ansible.builtin.include_role"]["name"], "ssh_authorized_keys")
        self.assertIn("mindless_macos_vm_user", str(keys["vars"]))
        self.assertIn("global_mindless_agent_ssh_keys", str(keys["vars"]))
        self.assertFalse((ROLE / 'templates/paths.sh.j2').exists())
        for path in [*(ROLE / 'tasks').glob('*.yml'), *(ROLE / 'templates').glob('*')]:
            self.assertNotIn('NPM_CONFIG_PREFIX', path.read_text())
        paths = next(t for t in tasks if t.get('ansible.builtin.blockinfile'))
        self.assertEqual(paths['ansible.builtin.blockinfile'], {
            'path': '{{ mindless_macos_vm_home }}/{{ item.item }}',
            'marker': '# {mark} ANSIBLE mindless macOS paths',
            'state': 'absent',
        })
        self.assertEqual(paths['when'], 'item.stat.exists')
        self.assertEqual(paths['loop'], '{{ mindless_macos_vm_legacy_shell_files.results }}')
        inspection = next(t for t in tasks
                          if t.get('register') == 'mindless_macos_vm_legacy_shell_files')
        self.assertTrue(inspection['ansible.builtin.stat']['follow'])
        startup_names = {'.zshenv', '.zprofile', '.profile', '.bash_profile', '.bashrc'}
        self.assertEqual(set(inspection['loop']), startup_names)
        # No replacement shell hooks, including nested tasks or template destinations.
        def check_startup_writes(task):
            for module in ('copy', 'template', 'lineinfile', 'blockinfile', 'file'):
                if f'ansible.builtin.{module}' not in task:
                    continue
                args = task[f'ansible.builtin.{module}']
                destination = args.get('dest', args.get('path', ''))
                if any(name in destination for name in startup_names) or task is paths:
                    self.assertEqual(args.get('state'), 'absent', task)
            for section in ('block', 'rescue', 'always'):
                for child in task.get(section, []):
                    check_startup_writes(child)
        for task in tasks:
            check_startup_writes(task)
        tools = next(t for t in tasks if t['name'] == 'Install tools with workload ownership')
        for name in ('Inspect user-prefix npm packages',
                     'Install pi into workload user npm prefix'):
            command = next(t for t in tools['block'] if t['name'] == name)
            argv = command['ansible.builtin.command']['argv']
            self.assertIn('--global', argv)
            self.assertEqual(argv[argv.index('--prefix') + 1],
                             '{{ mindless_macos_vm_home }}/.local')


if __name__ == "__main__":
    unittest.main()
