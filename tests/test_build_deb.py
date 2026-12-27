import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = PROJECT_ROOT / "build-deb.sh"


class BuildDebTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.project = self.root / "project with spaces"
        self.project.mkdir()
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.log = self.root / "command.log"

        shutil.copy2(BUILD_SCRIPT, self.project / "build-deb.sh")
        (self.project / "build-deb.sh").chmod(0o755)
        self._create_build_inputs()
        self._add_system_commands()
        self._write_command(
            "dpkg-deb",
            '''#!/bin/bash
printf '%s\\n' "$*" >> "$BUILD_DEB_TEST_LOG"
: > beacon-agent.deb
''',
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_build_inputs(self):
        (self.project / "beacon_agent").mkdir()
        (self.project / "DEBIAN").mkdir()
        (self.project / "SYSTEMD").mkdir()
        (self.project / "beacon_agent/__init__.py").write_text(
            'AGENT_VERSION="1.2.3",\n', encoding="utf-8"
        )
        (self.project / "DEBIAN/control").write_text(
            "Package: beacon-agent\n"
            "Version: __VERSION__\n"
            "Architecture: all\n"
            "Maintainer: Test <test@example.com>\n"
            "Description: Test package\n",
            encoding="utf-8",
        )
        (self.project / "DEBIAN/postinst").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.project / "SYSTEMD/beacon-agent.service").write_text(
            "Description=Beacon Agent __VERSION__\n", encoding="utf-8"
        )
        for filename in ("beacon_agent_main.py", "CHANGELOG", "LICENSE", "MANPAGE", "example_config.json"):
            (self.project / filename).write_text("test input\n", encoding="utf-8")

    def _add_system_commands(self):
        for command in ("cat", "chmod", "cp", "cut", "date", "find", "grep", "gzip", "mkdir", "mv", "rm", "sed", "tar", "tr"):
            command_path = shutil.which(command)
            self.assertIsNotNone(command_path, f"Required system command not found: {command}")
            (self.bin_dir / command).symlink_to(command_path)

    def _write_command(self, name, contents):
        command = self.bin_dir / name
        command.write_text(contents, encoding="utf-8")
        command.chmod(0o755)
        return command

    def _use_real_dpkg_deb(self):
        dpkg_deb = shutil.which("dpkg-deb")
        if dpkg_deb is None:
            self.skipTest("dpkg-deb is required to inspect a real Debian package")
        command = self.bin_dir / "dpkg-deb"
        command.unlink()
        command.symlink_to(dpkg_deb)
        return dpkg_deb

    def _run_build(self, **extra_env):
        env = os.environ.copy()
        env.update({
            "PATH": str(self.bin_dir),
            "BUILD_DEB_TEST_LOG": str(self.log),
        })
        env.update(extra_env)
        return subprocess.run(
            ["./build-deb.sh"],
            cwd=self.project,
            env=env,
            text=True,
            capture_output=True,
        )

    def _write_lintian(self, exit_code=0):
        return self._write_command(
            "lintian",
            f'''#!/bin/bash
printf '%s\\n' "$@" > "$LINTIAN_TEST_LOG"
exit {exit_code}
''',
        )

    def _write_docker(self, exit_code=0):
        return self._write_command(
            "docker",
            f'''#!/bin/bash
printf '%s\\n' "$@" > "$DOCKER_TEST_LOG"
exit {exit_code}
''',
        )

    def _run_env(self, **values):
        return {
            "LINTIAN_TEST_LOG": str(self.root / "lintian.log"),
            "DOCKER_TEST_LOG": str(self.root / "docker.log"),
            **values,
        }

    def test_prefers_host_lintian_and_uses_existing_validation_policy(self):
        self._write_lintian()

        result = self._run_build(**self._run_env())

        package = self.project / "dist/beacon-agent-1.2.3.deb"
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            ["--fail-on", "error,warning", "-i", str(package)],
            (self.root / "lintian.log").read_text(encoding="utf-8").splitlines(),
        )
        self.assertFalse((self.root / "docker.log").exists())
        self.assertIn("Successfully built beacon-agent-1.2.3.deb", result.stdout)

    def test_falls_back_to_debian_container_with_read_only_package_mount(self):
        self._write_docker()

        result = self._run_build(**self._run_env())

        package = self.project / "dist/beacon-agent-1.2.3.deb"
        docker_args = (self.root / "docker.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [
                "run",
                "--rm",
                "--volume",
                f"{package}:/package.deb:ro",
                "debian:stable-slim",
                "sh",
                "-ec",
                "apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends lintian && lintian --fail-on error,warning -i /package.deb",
            ],
            docker_args,
        )
        self.assertIn("Successfully built beacon-agent-1.2.3.deb", result.stdout)

    def test_fails_when_lintian_and_docker_are_both_unavailable(self):
        result = self._run_build()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("lintian is not installed and Docker is not available", result.stderr)
        self.assertNotIn("Successfully built", result.stdout)
        self.assertTrue((self.project / "dist/beacon-agent-1.2.3.deb").is_file())

    def test_propagates_host_lintian_failure(self):
        self._write_lintian(exit_code=23)

        result = self._run_build(**self._run_env())

        self.assertEqual(23, result.returncode)
        self.assertNotIn("Successfully built", result.stdout)

    def test_propagates_docker_fallback_failure(self):
        self._write_docker(exit_code=19)

        result = self._run_build(**self._run_env())

        self.assertEqual(19, result.returncode)
        self.assertNotIn("Successfully built", result.stdout)

    def test_builds_systemd_unit_under_usr_lib_in_real_package(self):
        dpkg_deb = self._use_real_dpkg_deb()
        self._write_lintian()

        result = self._run_build(**self._run_env())

        package = self.project / "dist/beacon-agent-1.2.3.deb"
        self.assertEqual(0, result.returncode, result.stderr)
        extracted = self.root / "extracted"
        subprocess.run(
            [dpkg_deb, "--extract", str(package), str(extracted)],
            check=True,
            text=True,
            capture_output=True,
        )
        service = extracted / "usr/lib/systemd/system/beacon-agent.service"
        self.assertTrue(service.is_file())
        self.assertEqual(
            "Description=Beacon Agent 1.2.3\n",
            service.read_text(encoding="utf-8"),
        )
        example_config = extracted / "usr/share/beacon-agent/example_config.json"
        self.assertEqual("test input\n", example_config.read_text(encoding="utf-8"))
        shutil.rmtree(extracted / "usr/share/doc")
        self.assertTrue(example_config.is_file())
        self.assertFalse((extracted / "lib").exists())


if __name__ == "__main__":
    unittest.main()