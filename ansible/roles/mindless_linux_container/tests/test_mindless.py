"""Run with: python -m unittest discover -s roles/mindless_linux_container/tests"""

import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

import jinja2
import yaml

ROLE = Path(__file__).resolve().parents[1]
QUADLET = Path("/usr/libexec/podman/quadlet")


class MindlessTests(unittest.TestCase):
    def test_container_authorized_keys(self):
        template = jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(
            (ROLE / "templates/authorized_keys.j2").read_text()
        )
        personal = "ssh-ed25519 AAAA-personal personal"
        agent = "ssh-ed25519 AAAA-agent agent"
        for shared, expected in (
            ({}, [personal]),
            ({"global_mindless_agent_ssh_keys": []}, [personal]),
            ({"global_mindless_agent_ssh_keys": [agent]}, [personal, agent]),
            ({"global_mindless_agent_ssh_keys": [personal, agent, agent]}, [personal, agent]),
        ):
            with self.subTest(shared=shared):
                rendered = template.render(mindless_ssh_authorized_keys=[personal], **shared)
                self.assertEqual(
                    [line for line in rendered.splitlines() if line.strip()], expected,
                )

    def test_configured_mindless_public_key_is_authorized_in_container(self):
        keys = yaml.safe_load(
            (ROLE.parents[1] / 'group_vars/all/sshkeys.yml').read_text()
        )['global_mindless_agent_ssh_keys']
        self.assertTrue(any(key.endswith(' mindless-ssh-key') for key in keys))
        template = jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(
            (ROLE / 'templates/authorized_keys.j2').read_text()
        )
        rendered = template.render(
            mindless_ssh_authorized_keys=[], global_mindless_agent_ssh_keys=keys,
        )
        self.assertEqual([line for line in rendered.splitlines() if line.strip()], keys)
        defaults = yaml.safe_load((ROLE / 'defaults/main.yml').read_text())
        self.assertEqual(defaults['mindless_container_user'], 'mindless')
        sshd = (ROLE / 'templates/sshd_config.j2').read_text()
        self.assertIn('AllowUsers {{ mindless_container_user }}', sshd)
        self.assertIn('/etc/mindless/config/authorized_keys', sshd)

    def test_host_authorized_keys_exclude_agent_keys(self):
        plays = yaml.safe_load((ROLE.parents[1] / "_mindless.yml").read_text())
        play = plays[0]
        self.assertEqual(play["hosts"], "mindless")
        self.assertEqual(play["roles"][0]["role"], "mindless_linux_container")
        host_keys = next(role for role in play["roles"]
                         if role["role"] == "ssh_authorized_keys")
        expression = host_keys["vars"]["ssh_authorized_keys_users"]
        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        keys = env.compile_expression(expression.removeprefix("{{").removesuffix("}}"))(
            mindless_host_user="mindless",
            mindless_ssh_authorized_keys=["personal-key"],
            global_mindless_agent_ssh_keys=["agent-key"],
        )
        self.assertEqual(keys, {"mindless": ["personal-key"]})
        tasks = yaml.safe_load((ROLE / "tasks/main.yml").read_text())
        key_task = next(task for task in tasks
                        if task.get("ansible.builtin.template", {}).get("src")
                        == "authorized_keys.j2")
        self.assertEqual(
            key_task["ansible.builtin.template"]["dest"],
            "/etc/mindless/config/authorized_keys",
        )

    def test_forwarding_policy(self):
        values = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
        template = jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(
            (ROLE / "templates/sshd_config.j2").read_text()
        )
        config = dict(
            line.split(None, 1)
            for line in template.render(**values).splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
        self.assertNotEqual(config.get("DisableForwarding", "no"), "yes")
        for directive, expected in {
            "X11Forwarding": "yes",
            "X11UseLocalhost": "yes",
            "XAuthLocation": "/usr/bin/xauth",
            "AllowAgentForwarding": "no",
            "AllowTcpForwarding": "local",
            "PermitListen": "none",
            "GatewayPorts": "no",
            "AllowStreamLocalForwarding": "remote",
            "PermitTunnel": "no",
        }.items():
            with self.subTest(directive=directive):
                self.assertEqual(config[directive], expected)
        containerfile = (ROLE / "templates/Containerfile.j2").read_text()
        for package in ("xorg-x11-xauth", "waypipe"):
            with self.subTest(package=package):
                self.assertIn(f"        {package} \\", containerfile)

    def test_userspace_socks_listener(self):
        dropin = (ROLE / "files/tailscaled-workspace.conf").read_text()
        command = next(line.removeprefix("ExecStart=") for line in dropin.splitlines()
                       if line.startswith("ExecStart=/"))
        args = shlex.split(command)
        self.assertIn("--tun=userspace-networking", args)
        self.assertEqual(
            [arg for arg in args if arg.startswith("--socks5-server")],
            ["--socks5-server=127.0.0.1:1055"],
        )

    def test_tailnet_ssh_proxy(self):
        values = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
        template = jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(
            (ROLE / "templates/ssh_config_tailnet.conf.j2").read_text()
        )
        for tailnet in ("example-tailnet.ts.net", "other-tailnet.ts.net"):
            with self.subTest(tailnet=tailnet):
                values["global_tailscale_tailnet"] = tailnet
                lines = [line.strip() for line in template.render(**values).splitlines()
                         if line.strip() and not line.lstrip().startswith("#")]
                self.assertEqual(lines, [
                    f"Host *.{tailnet}",
                    "ProxyCommand /usr/bin/ncat --proxy-type socks5 "
                    "--proxy 127.0.0.1:1055 --proxy-dns remote %h %p",
                    "Host *",
                ])

    @unittest.skipUnless(Path('/usr/bin/ssh').is_file(), 'OpenSSH client unavailable')
    def test_effective_tailnet_ssh_proxy(self):
        template = jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(
            (ROLE / 'templates/ssh_config_tailnet.conf.j2').read_text()
        )
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'ssh_config'
            config.write_text(template.render(global_tailscale_tailnet='example.ts.net')
                              + '\nServerAliveInterval 37\n')
            for host, proxied in (('peer.example.ts.net', True), ('example.org', False)):
                with self.subTest(host=host):
                    result = subprocess.run(
                        ['/usr/bin/ssh', '-G', '-F', str(config), host],
                        check=True, capture_output=True, text=True,
                    )
                    options = dict(line.split(None, 1) for line in result.stdout.splitlines())
                    self.assertEqual('proxycommand' in options, proxied)
                    self.assertEqual(options['serveraliveinterval'], '37')

    def test_tailnet_ssh_proxy_build(self):
        values = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
        values["global_tailscale_tailnet"] = "example-tailnet.ts.net"
        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters["quote"] = shlex.quote
        containerfile = env.from_string(
            (ROLE / "templates/Containerfile.j2").read_text()
        ).render(**values)
        self.assertIn("        nmap-ncat \\", containerfile)
        self.assertIn(
            "COPY tailscaled-workspace.conf "
            "/etc/systemd/system/tailscaled.service.d/workspace.conf",
            containerfile,
        )
        self.assertIn(
            "COPY ssh_config_tailnet.conf /etc/ssh/ssh_config.d/20-mindless-tailnet.conf",
            containerfile,
        )
        tasks = yaml.safe_load((ROLE / "tasks/main.yml").read_text())
        render = next(task for task in tasks if task["name"] == "Render container services")
        self.assertIn("ssh_config_tailnet.conf", render["loop"])
        self.assertEqual(render["ansible.builtin.template"]["src"], "{{ item }}.j2")
        self.assertEqual(
            render["ansible.builtin.template"]["dest"], "/etc/mindless/config/{{ item }}",
        )
        build = next(task for task in tasks if task["name"] == "Build rootless container image")
        image = next(task for task in build["block"] if task["name"] == "Build developer image")
        self.assertIn(f"{render['register']}.changed", image["when"])

    def test_secret_rotation(self):
        tasks = yaml.safe_load((ROLE / "tasks/main.yml").read_text())
        build = next(task for task in tasks if task["name"] == "Build rootless container image")
        secret = next(task for task in build["block"]
                      if task["name"] == "Configure rootless container secret")
        inspect = next(task for task in secret["block"]
                       if task["name"] == "Inspect managed secret data")
        update = next(task for task in secret["block"]
                      if task["name"] == "Create or rotate managed secret")
        for task in (inspect, update):
            self.assertTrue(task["no_log"])
            self.assertFalse(task["diff"])
        self.assertEqual(
            update["ansible.builtin.command"]["stdin"],
            "{{ mindless_1password_service_account_token }}",
        )
        self.assertFalse(update["ansible.builtin.command"]["stdin_add_newline"])
        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters["from_json"] = json.loads
        condition = env.compile_expression(update["when"])
        for rc, current, desired, expected in (
            (1, None, "new", True),
            (0, "same", "same", False),
            (0, "old", "new", True),
            (0, "new\n", "new", True),
        ):
            with self.subTest(rc=rc, current=current):
                self.assertEqual(condition(
                    mindless_secret_exists={"rc": rc},
                    mindless_secret_inspect={} if rc else {
                        "stdout": json.dumps([{"SecretData": current}])
                    },
                    mindless_1password_service_account_token=desired,
                ), expected)

    @unittest.skipUnless(QUADLET.is_file(), "Podman Quadlet generator unavailable")
    def test_quadlet_generation(self):
        values = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
        template = jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(
            (ROLE / "templates/mindless.container.j2").read_text()
        )
        for token in ("", "sensitive-token"):
            with self.subTest(secret=bool(token)), tempfile.TemporaryDirectory() as directory:
                values.update(
                    mindless_1password_service_account_token=token,
                    mindless_container_uid="1234",
                    mindless_container_gid="2345",
                )
                root = Path(directory)
                source, output = root / "source", root / "output"
                source.mkdir()
                output.mkdir()
                (source / "mindless.container").write_text(template.render(**values))
                subprocess.run(
                    [str(QUADLET), "--user", str(output)],
                    env=dict(os.environ, QUADLET_UNIT_DIRS=str(source)),
                    check=True, capture_output=True, text=True,
                )
                unit = (output / "mindless.service").read_text()
                self.assertIn("mindless-workspace:/workspace:U,Z", unit)
                self.assertIn(
                    "/etc/mindless/config/machine-id:/etc/machine-id:ro", unit,
                )
                if token:
                    self.assertIn(
                        "--secret mindless-1password-service-account-token,"
                        "target=/etc/mindless/secrets/1password-service-account-token,"
                        "uid=1234,gid=2345,mode=0400", unit,
                    )
                    self.assertNotIn(token, unit)
                else:
                    self.assertNotIn("--secret", unit)
                # Stop propagation and teardown ordering are separate dependencies.
                for relation in ("BindsTo", "After"):
                    dependencies = " ".join(
                        line.partition("=")[2]
                        for line in unit.splitlines()
                        if line.startswith(relation + "=")
                    ).split()
                    self.assertIn("mindless-firewall.service", dependencies)
                self.assertEqual(
                    (output / "default.target.wants/mindless.service").resolve(),
                    output / "mindless.service",
                )


if __name__ == "__main__":
    unittest.main()
