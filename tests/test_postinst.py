import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
POSTINST = PROJECT_ROOT / "DEBIAN/postinst"


class PostinstTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.config_dir = self.root / "etc/beacon-agent"
        self.config_file = self.config_dir / "config.json"
        self.example_config = self.root / "usr/share/beacon-agent/example_config.json"
        self.python_package_dir = self.root / "usr/lib/python3/dist-packages/beacon_agent"
        self.systemd_run_dir = self.root / "run/systemd/system"
        self.systemd_run_dir.mkdir(parents=True)
        self.example_config.parent.mkdir(parents=True)
        self.example_contents = '{"agent": {"api_type": "Simulated"}}\n'
        self.example_config.write_text(self.example_contents, encoding="utf-8")
        self.log = self.root / "commands.log"

        script = POSTINST.read_text(encoding="utf-8")
        replacements = {
            'CONFIG_DIR="/etc/beacon-agent"': f"CONFIG_DIR={shlex.quote(str(self.config_dir))}",
            'EXAMPLE_CONFIG="/usr/share/beacon-agent/example_config.json"': (
                f"EXAMPLE_CONFIG={shlex.quote(str(self.example_config))}"
            ),
            'PYTHON_PACKAGE_DIR="/usr/lib/python3/dist-packages/beacon_agent/"': (
                f"PYTHON_PACKAGE_DIR={shlex.quote(str(self.python_package_dir))}/"
            ),
            'SYSTEMD_RUN_DIR="/run/systemd/system"': (
                f"SYSTEMD_RUN_DIR={shlex.quote(str(self.systemd_run_dir))}"
            ),
        }
        for old, new in replacements.items():
            self.assertIn(old, script)
            script = script.replace(old, new)
        self.script = self.root / "postinst"
        self.script.write_text(script, encoding="utf-8")
        self.script.chmod(0o755)

        self._write_command(
            "python3",
            '''#!/bin/bash
printf 'python3 %s\\n' "$*" >> "$POSTINST_TEST_LOG"
''',
        )
        self._write_command(
            "deb-systemd-helper",
            '''#!/bin/bash
printf 'deb-systemd-helper %s\\n' "$*" >> "$POSTINST_TEST_LOG"
if [ "$1" = "--quiet" ] && [ "$2" = "was-enabled" ]; then
    exit 0
fi
''',
        )
        self._write_command(
            "systemctl",
            '''#!/bin/bash
printf 'systemctl %s\\n' "$*" >> "$POSTINST_TEST_LOG"
''',
        )
        self._write_command(
            "deb-systemd-invoke",
            '''#!/bin/bash
if [ -f "$POSTINST_TEST_CONFIG" ]; then
    config_state=present
else
    config_state=missing
fi
printf 'deb-systemd-invoke %s config=%s\\n' "$*" "$config_state" >> "$POSTINST_TEST_LOG"
''',
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _write_command(self, name, contents):
        command = self.bin_dir / name
        command.write_text(contents, encoding="utf-8")
        command.chmod(0o755)

    def _run_postinst(self, *args):
        env = os.environ.copy()
        env.update({
            "PATH": f"{self.bin_dir}{os.pathsep}{env['PATH']}",
            "POSTINST_TEST_LOG": str(self.log),
            "POSTINST_TEST_CONFIG": str(self.config_file),
        })
        return subprocess.run(
            ["bash", str(self.script), *args],
            env=env,
            text=True,
            capture_output=True,
        )

    def _log_lines(self):
        if not self.log.exists():
            return []
        return self.log.read_text(encoding="utf-8").splitlines()

    def test_creates_config_and_directory_on_first_install_before_starting_service(self):
        result = self._run_postinst("configure")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config_file.read_text(encoding="utf-8"), self.example_contents)
        self.assertEqual(self.config_file.stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.root / "usr/share/doc").exists())
        lines = self._log_lines()
        self.assertTrue(any(line.startswith("python3 -m compileall ") for line in lines))
        self.assertIn("deb-systemd-invoke start beacon-agent.service config=present", lines)
        self.assertLess(
            next(index for index, line in enumerate(lines) if line.startswith("python3 ")),
            next(index for index, line in enumerate(lines) if line.startswith("deb-systemd-invoke ")),
        )

    def test_creates_config_when_directory_already_exists(self):
        self.config_dir.mkdir(parents=True)

        result = self._run_postinst("configure")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config_file.read_text(encoding="utf-8"), self.example_contents)
        self.assertEqual(self.config_file.stat().st_mode & 0o777, 0o600)

    def test_preserves_existing_config_and_permissions(self):
        self.config_dir.mkdir(parents=True)
        self.config_dir.chmod(0o700)
        self.config_file.write_text("user configuration\n", encoding="utf-8")
        self.config_file.chmod(0o640)

        result = self._run_postinst("configure")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config_file.read_text(encoding="utf-8"), "user configuration\n")
        self.assertEqual(self.config_file.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.config_dir.stat().st_mode & 0o777, 0o700)

    def test_preserves_valid_config_symlink_and_target(self):
        self.config_dir.mkdir(parents=True)
        target = self.root / "managed/config.json"
        target.parent.mkdir()
        target.write_text("linked configuration\n", encoding="utf-8")
        target.chmod(0o640)
        self.config_file.symlink_to(target)

        result = self._run_postinst("configure")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.config_file.is_symlink())
        self.assertEqual(self.config_file.resolve(), target)
        self.assertEqual(target.read_text(encoding="utf-8"), "linked configuration\n")
        self.assertEqual(target.stat().st_mode & 0o777, 0o640)
        self.assertIn("deb-systemd-invoke start beacon-agent.service config=present", self._log_lines())

    def test_dangling_config_symlink_is_preserved_and_service_is_not_started(self):
        self.config_dir.mkdir(parents=True)
        target = self.root / "missing/config.json"
        self.config_file.symlink_to(target)

        result = self._run_postinst("configure")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.config_file.is_symlink())
        self.assertFalse(target.exists())
        self.assertIn("dangling or invalid symlink", result.stderr)
        self.assertFalse(any(line.startswith("deb-systemd-invoke ") for line in self._log_lines()))

    def test_non_regular_config_path_prevents_service_start(self):
        self.config_dir.mkdir(parents=True)
        self.config_file.mkdir()

        result = self._run_postinst("configure")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("not a regular file", result.stderr)
        self.assertFalse(any(line.startswith("deb-systemd-invoke ") for line in self._log_lines()))

    def test_abort_actions_keep_systemd_helper_handling(self):
        self.config_dir.mkdir(parents=True)
        self.config_file.write_text("valid config\n", encoding="utf-8")

        for action in ("abort-upgrade", "abort-deconfigure", "abort-remove"):
            with self.subTest(action=action):
                self.log.unlink(missing_ok=True)
                result = self._run_postinst(action)

                self.assertEqual(result.returncode, 0, result.stderr)
                lines = self._log_lines()
                self.assertIn("deb-systemd-helper unmask beacon-agent.service", lines)
                self.assertIn("deb-systemd-helper --quiet was-enabled beacon-agent.service", lines)
                self.assertTrue(any(line.startswith("deb-systemd-invoke start ") for line in lines))

    def test_abort_upgrade_restarts_when_previous_version_is_supplied(self):
        self.config_dir.mkdir(parents=True)
        self.config_file.write_text("valid config\n", encoding="utf-8")

        result = self._run_postinst("abort-upgrade", "0.2.7")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("deb-systemd-invoke restart beacon-agent.service config=present", self._log_lines())


if __name__ == "__main__":
    unittest.main()