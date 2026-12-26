"""Run with: python -m unittest discover -s roles/mindless/tests"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import jinja2
import yaml

ROLE = Path(__file__).resolve().parents[1]
QUADLET = Path("/usr/libexec/podman/quadlet")


class MindlessTests(unittest.TestCase):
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
