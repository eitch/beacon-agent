import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RELEASE_SCRIPT = PROJECT_ROOT / "release.sh"


class ReleaseScriptTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.remote = self.root / "origin.git"
        self.log = self.root / "commands.log"
        self.real_git = shutil.which("git")
        self.assertIsNotNone(self.real_git)

        shutil.copy2(RELEASE_SCRIPT, self.repo / "release.sh")
        self._write("setup.py", '''from setuptools import setup

setup(
    name="beacon_agent",
    version="0.2.6",
)
''')
        self._write("beacon_agent/__init__.py", 'AGENT_VERSION="0.2.6"\n')
        self._write("CHANGELOG", '''beacon-agent (0.2.6) stable; urgency=low

  * Previous release

 -- Release Test <release@example.test>  Fri, 04 Dec 2026 08:55:19 +0000
''')
        self._write("build-all.sh", '''#!/usr/bin/env bash
set -e
printf 'build\\n' >> "$RELEASE_TEST_LOG"
if [[ "${BUILD_FAIL:-}" == 1 ]]; then
    exit 23
fi
version="$(sed -n 's/^AGENT_VERSION="\\([^"]*\\)"$/\\1/p' beacon_agent/__init__.py)"
mkdir -p dist
touch "dist/beacon-agent-${version}.deb" "dist/beacon-agent-${version}.tar.gz"
''', executable=True)
        self._write("fake-git", '''#!/usr/bin/env bash
printf 'git %s\\n' "$*" >> "$RELEASE_TEST_LOG"
if [[ "${GIT_PUSH_FAIL:-}" == 1 && "$1" == push ]]; then
    exit 17
fi
args=()
for arg in "$@"; do
    [[ "$arg" == --sign ]] || args+=("$arg")
done
exec "$REAL_GIT" "${args[@]}"
''', executable=True)
        self._write("fake-gh", '''#!/usr/bin/env bash
printf 'gh' >> "$RELEASE_TEST_LOG"
args=("$@")
for ((index = 0; index < ${#args[@]}; index++)); do
    arg="${args[index]}"
    printf ' <%q>' "$arg" >> "$RELEASE_TEST_LOG"
    if [[ "$arg" == --notes ]]; then
        printf '%s' "${args[index + 1]}" > "$RELEASE_TEST_NOTES"
    fi
done
printf '\\n' >> "$RELEASE_TEST_LOG"
if [[ "$1" == auth && "${GH_AUTH_FAIL:-}" == 1 ]]; then
    exit 19
fi
if [[ "$1" == release && "$2" == create && "${GH_RELEASE_FAIL:-}" == 1 ]]; then
    exit 21
fi
''', executable=True)

        subprocess.run([self.real_git, "init", "--bare", str(self.remote)], check=True, capture_output=True)
        self._git("init", "-b", "main")
        self._git("config", "user.name", "Release Test")
        self._git("config", "user.email", "release@example.test")
        self._git(
            "add",
            "setup.py",
            "beacon_agent/__init__.py",
            "CHANGELOG",
            "build-all.sh",
            "release.sh",
            "fake-git",
            "fake-gh",
        )
        self._git("commit", "-m", "Initial test repository")
        self._git("tag", "v0.2.6")
        self._git("remote", "add", "origin", str(self.remote))
        self._git("push", "-u", "origin", "main")
        self._git("push", "origin", "v0.2.6")

    def tearDown(self):
        self.temp_dir.cleanup()

    def _write(self, relative_path, text, executable=False):
        path = self.repo / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        if executable:
            path.chmod(0o755)

    def _git(self, *args):
        return subprocess.run(
            [self.real_git, *args],
            cwd=self.repo,
            check=True,
            text=True,
            capture_output=True,
        )

    def _run_release(self, *args, **extra_env):
        env = os.environ.copy()
        env.update({
            "PATH": f"{self.bin_dir}:{env['PATH']}",
            "REAL_GIT": self.real_git,
            "RELEASE_TEST_LOG": str(self.log),
            "RELEASE_TEST_NOTES": str(self.root / "release-notes.md"),
        })
        env.update(extra_env)
        git_wrapper = self.bin_dir / "git"
        gh_wrapper = self.bin_dir / "gh"
        shutil.copy2(self.repo / "fake-git", git_wrapper)
        shutil.copy2(self.repo / "fake-gh", gh_wrapper)
        git_wrapper.chmod(0o755)
        gh_wrapper.chmod(0o755)
        return subprocess.run(
            ["./release.sh", *args],
            cwd=self.repo,
            env=env,
            text=True,
            capture_output=True,
        )

    def _log(self):
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""

    def _add_commit(self, subject):
        history = self.repo / "history.txt"
        with history.open("a", encoding="utf-8") as destination:
            destination.write(subject + "\n")
        self._git("add", "history.txt")
        self._git("commit", "-m", subject)

    def test_release_updates_metadata_builds_commits_tags_pushes_and_publishes_assets(self):
        self._git("tag", "-d", "v0.2.6")
        self._git("tag", "v0.2.5")
        self._add_commit("Change included in previous release")
        self._git("tag", "v0.2.6")
        self._git("push", "--force", "origin", "v0.2.6")
        self._add_commit("Fix Docker alerts")
        self._add_commit("Improve release checks")

        result = self._run_release("0.2.7")

        self.assertEqual(0, result.returncode, result.stderr)
        setup = (self.repo / "setup.py").read_text(encoding="utf-8")
        package = (self.repo / "beacon_agent/__init__.py").read_text(encoding="utf-8")
        changelog = (self.repo / "CHANGELOG").read_text(encoding="utf-8")
        self.assertIn('version="0.2.7"', setup)
        self.assertEqual('AGENT_VERSION="0.2.7"\n', package)
        self.assertTrue(changelog.startswith("beacon-agent (0.2.7) stable; urgency=low\n\n"))
        self.assertIn("  * Improve release checks\n  * Fix Docker alerts\n", changelog)
        self.assertIn(" -- Release Test <release@example.test>  ", changelog)
        self.assertIn("\n\nbeacon-agent (0.2.6) stable; urgency=low", changelog)

        self.assertEqual("Release 0.2.7", self._git("log", "-1", "--format=%s").stdout.strip())
        self.assertEqual("v0.2.7", self._git("describe", "--tags", "--exact-match").stdout.strip())
        tag_details = self._git("cat-file", "-t", "v0.2.7").stdout.strip()
        self.assertEqual("tag", tag_details)
        assets = {path.name for path in (self.repo / "dist").iterdir()}
        self.assertEqual({"beacon-agent-0.2.7.deb", "beacon-agent-0.2.7.tar.gz"}, assets)

        log = self._log()
        self.assertIn("git tag --sign -a v0.2.7 -m Release v0.2.7", log)
        self.assertIn("<--verify-tag>", log)
        self.assertIn("<dist/beacon-agent-0.2.7.deb>", log)
        self.assertIn("<dist/beacon-agent-0.2.7.tar.gz>", log)
        self.assertIn("Fix Docker alerts", log)
        self.assertEqual(
            "- Improve release checks\n- Fix Docker alerts\n",
            (self.root / "release-notes.md").read_text(encoding="utf-8"),
        )
        self.assertNotIn("Initial test repository", changelog)
        self.assertNotIn("Initial test repository", log)
        self.assertNotIn("Change included in previous release", changelog)
        self.assertNotIn("Change included in previous release", log)
        self.assertLess(log.index("build\n"), log.index("git commit -m Release 0.2.7"))
        self.assertLess(log.index("git commit -m Release 0.2.7"), log.index("git tag --sign"))
        self.assertLess(log.index("git tag --sign"), log.index("git push --follow-tags"))
        self.assertLess(log.index("git push --follow-tags"), log.index("gh <release> <create>"))
        self.assertIn("refs/tags/v0.2.7", self._git("ls-remote", "--tags", "origin", "refs/tags/v0.2.7").stdout)
        self.assertIn(
            "refs/heads/main",
            self._git("ls-remote", "origin", "refs/heads/main").stdout,
        )
        self.assertEqual(
            {"CHANGELOG", "beacon_agent/__init__.py", "setup.py"},
            set(self._git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").stdout.splitlines()),
        )

    def test_rejects_missing_or_malformed_arguments_before_release_commands(self):
        for args in ((), ("0.2",), ("0.2.7", "Unexpected entry")):
            with self.subTest(args=args):
                result = self._run_release(*args)
                self.assertNotEqual(0, result.returncode)
                self.assertEqual("", self._log())

    def test_rejects_missing_previous_tag_before_modifying_metadata(self):
        self._git("tag", "-d", "v0.2.6")
        self._add_commit("Change without a previous tag")
        original_setup = (self.repo / "setup.py").read_text(encoding="utf-8")
        original_package = (self.repo / "beacon_agent/__init__.py").read_text(encoding="utf-8")
        original_changelog = (self.repo / "CHANGELOG").read_text(encoding="utf-8")

        result = self._run_release("0.2.7")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("No reachable previous tag", result.stderr)
        self.assertEqual(original_setup, (self.repo / "setup.py").read_text(encoding="utf-8"))
        self.assertEqual(original_package, (self.repo / "beacon_agent/__init__.py").read_text(encoding="utf-8"))
        self.assertEqual(original_changelog, (self.repo / "CHANGELOG").read_text(encoding="utf-8"))
        self.assertNotIn("build\n", self._log())

    def test_rejects_unreachable_previous_tag_before_modifying_metadata(self):
        self._git("tag", "-d", "v0.2.6")
        tree = self._git("rev-parse", "HEAD^{tree}").stdout.strip()
        unreachable_commit = self._git("commit-tree", tree, "-m", "Unreachable previous release").stdout.strip()
        self._git("tag", "v0.2.6", unreachable_commit)
        self._add_commit("Change after unreachable tag")
        original_changelog = (self.repo / "CHANGELOG").read_text(encoding="utf-8")

        result = self._run_release("0.2.7")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("No reachable previous tag", result.stderr)
        self.assertEqual(original_changelog, (self.repo / "CHANGELOG").read_text(encoding="utf-8"))
        self.assertNotIn("build\n", self._log())

    def test_rejects_no_commits_since_previous_tag_before_modifying_metadata(self):
        original_setup = (self.repo / "setup.py").read_text(encoding="utf-8")
        original_package = (self.repo / "beacon_agent/__init__.py").read_text(encoding="utf-8")
        original_changelog = (self.repo / "CHANGELOG").read_text(encoding="utf-8")

        result = self._run_release("0.2.7")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("No commits found since previous tag", result.stderr)
        self.assertEqual(original_setup, (self.repo / "setup.py").read_text(encoding="utf-8"))
        self.assertEqual(original_package, (self.repo / "beacon_agent/__init__.py").read_text(encoding="utf-8"))
        self.assertEqual(original_changelog, (self.repo / "CHANGELOG").read_text(encoding="utf-8"))
        self.assertNotIn("build\n", self._log())

    def test_supports_annotated_previous_tag(self):
        self._git("tag", "-d", "v0.2.6")
        self._git("tag", "-a", "v0.2.6", "-m", "Previous release")
        self._add_commit("Annotated tag follow-up")

        result = self._run_release("0.2.7")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("tag", self._git("cat-file", "-t", "v0.2.6").stdout.strip())
        self.assertEqual("- Annotated tag follow-up\n", (self.root / "release-notes.md").read_text(encoding="utf-8"))

    def test_rejects_shallow_repository_before_modifying_metadata(self):
        head = self._git("rev-parse", "HEAD").stdout.strip()
        (self.repo / ".git/shallow").write_text(head + "\n", encoding="utf-8")
        original_changelog = (self.repo / "CHANGELOG").read_text(encoding="utf-8")

        result = self._run_release("0.2.7")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("shallow", result.stderr.lower())
        self.assertEqual(original_changelog, (self.repo / "CHANGELOG").read_text(encoding="utf-8"))
        self.assertNotIn("build\n", self._log())

    def test_rejects_dirty_worktree(self):
        (self.repo / "uncommitted.txt").write_text("leave me", encoding="utf-8")

        result = self._run_release("0.2.7")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("worktree must be clean", result.stderr)
        self.assertIn("git status --porcelain", self._log())
        self.assertNotIn("build\n", self._log())
        self.assertNotIn("gh ", self._log())
        self.assertTrue((self.repo / "uncommitted.txt").exists())

    def test_rejects_upstream_that_does_not_match_branch_name(self):
        self._git("push", "origin", "main:other")
        self._git("branch", "--set-upstream-to=origin/other", "main")

        result = self._run_release("0.2.7")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("must track its same-named branch on origin", result.stderr)
        self.assertNotIn("build\n", self._log())

    def test_rejects_inconsistent_metadata(self):
        (self.repo / "beacon_agent/__init__.py").write_text('AGENT_VERSION="0.2.5"\n', encoding="utf-8")
        self._git("add", "beacon_agent/__init__.py")
        self._git("commit", "-m", "Introduce inconsistent metadata")
        self._git("push", "origin", "main")

        result = self._run_release("0.2.7")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Release metadata is inconsistent", result.stderr)
        self.assertNotIn("build\n", self._log())

    def test_rejects_local_and_remote_duplicate_tags(self):
        self._git("tag", "-a", "v0.2.7", "-m", "existing")
        result = self._run_release("0.2.7")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Local tag v0.2.7 already exists", result.stderr)

        self._git("tag", "-d", "v0.2.7")
        self._git("tag", "-a", "v0.2.7", "-m", "existing")
        self._git("push", "origin", "v0.2.7")
        self._git("tag", "-d", "v0.2.7")
        result = self._run_release("0.2.7")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Remote tag v0.2.7 already exists", result.stderr)
        self.assertNotIn("build\n", self._log())

    def test_stops_on_build_failure_before_commit_tag_or_publish(self):
        self._add_commit("Build failure case")
        result = self._run_release("0.2.7", BUILD_FAIL="1")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Release stopped during build", result.stderr)
        self.assertIn('AGENT_VERSION="0.2.7"', (self.repo / "beacon_agent/__init__.py").read_text(encoding="utf-8"))
        self.assertNotIn("git commit", self._log())
        self.assertNotIn("git tag --sign", self._log())
        self.assertNotIn("gh <release>", self._log())

    def test_refuses_to_delete_existing_dist_files_noninteractively(self):
        dist = self.repo / "dist"
        dist.mkdir()
        existing = dist / "keep-me.txt"
        existing.write_text("existing artifact", encoding="utf-8")
        self._git("add", "dist/keep-me.txt")
        self._git("commit", "-m", "Add existing build artifact")
        self._git("push", "origin", "main")

        self._add_commit("Existing dist case")
        result = self._run_release("0.2.7")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("dist/ is not empty", result.stderr)
        self.assertEqual("existing artifact", existing.read_text(encoding="utf-8"))
        self.assertNotIn("build\n", self._log())

    def test_push_failure_stops_before_github_release_and_explains_recovery(self):
        self._add_commit("Push failure case")
        result = self._run_release("0.2.7", GIT_PUSH_FAIL="1")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Release stopped during push", result.stderr)
        self.assertIn("inspect the remote before retrying", result.stderr)
        self.assertIn("git tag --sign", self._log())
        self.assertNotIn("gh <release>", self._log())
        self.assertEqual("tag", self._git("cat-file", "-t", "v0.2.7").stdout.strip())

    def test_github_release_failure_reports_that_tag_was_already_pushed(self):
        self._add_commit("GitHub failure case")
        result = self._run_release("0.2.7", GH_RELEASE_FAIL="1")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Release stopped during github", result.stderr)
        self.assertIn("branch and tag were pushed", result.stderr)
        remote_tags = self._git("ls-remote", "--tags", "origin", "refs/tags/v0.2.7").stdout
        self.assertIn("refs/tags/v0.2.7", remote_tags)
        self.assertIn("gh <release> <create>", self._log())


if __name__ == "__main__":
    unittest.main()
