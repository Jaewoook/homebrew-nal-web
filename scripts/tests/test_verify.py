import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

VERIFIER = Path(__file__).resolve().parents[1] / "verify"
GIT = shutil.which("git")
HAS_YAML = importlib.util.find_spec("yaml") is not None


class VerifierTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # Resolve symlinks (macOS /var -> /private/var) so safe_file's
        # realpath comparison is stable.
        self.root = Path(temp.name).resolve()
        self.git("init", "--quiet")
        self.git("config", "user.name", "Verifier Test")
        self.git("config", "user.email", "verify@example.invalid")
        self.git("config", "core.hooksPath", os.devnull)
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args):
        return subprocess.check_output([GIT, *args], cwd=self.root, text=True)

    def write(self, name, contents="key: value\n", executable=False):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
        if executable:
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "--quiet", "--allow-empty", "-m", "test(repo): fixture")

    def verify(self, *args, env=None):
        return subprocess.run(
            [sys.executable, VERIFIER, *args],
            cwd=self.root,
            env=env,
            text=True,
            capture_output=True,
        )

    def assert_succeeded(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def make_stub_bin(self, node_version="v24.19.0", yarn_exit=0):
        bin_dir = self.root / ".stub-bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        self.write(".stub-bin/node", f"#!/bin/sh\necho {node_version}\n", executable=True)
        self.write(
            ".stub-bin/yarn",
            f"#!/bin/sh\nexit {yarn_exit}\n",
            executable=True,
        )
        env = os.environ.copy()
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        return env

    def test_affected_unions_branch_staged_unstaged_and_untracked_changes(self):
        self.write(".gitignore", "ignored/\n")
        self.write(".github/workflows/ci.yml")
        self.write("scripts/check.sh", "#!/bin/sh\ntrue\n")
        self.write("docker-compose.yml")
        self.write("README.md", "# test\n")
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

        # Committed branch change in .github
        self.write(".github/workflows/new.yml")
        self.commit()
        # Staged change in scripts
        self.write("scripts/check.sh", "#!/bin/sh\necho hi\n")
        self.git("add", "scripts/check.sh")
        # Untracked ignored file should not appear
        self.write("ignored/file.yml")

        output = self.assert_succeeded(self.verify("--list"))
        self.assertIn(".github/workflows/ci.yml", output)
        self.assertIn(".github/workflows/new.yml", output)
        self.assertIn("scripts/check.sh", output)
        self.assertNotIn("docker-compose.yml", output)
        self.assertNotIn("ignored/file.yml", output)

    def test_rename_and_deletion_select_old_and_new_components(self):
        self.write(".github/move.yml")
        self.write(".github/keep.yml")
        self.write("scripts/delete.sh", "#!/bin/sh\ntrue\n")
        self.write("scripts/keep.sh", "#!/bin/sh\ntrue\n")
        self.commit()

        self.git("mv", ".github/move.yml", "docker-compose.yml")
        self.git("rm", "--quiet", "scripts/delete.sh")

        output = self.assert_succeeded(self.verify("--list"))
        self.assertIn(".github/keep.yml", output)
        self.assertIn("docker-compose.yml", output)
        self.assertIn("scripts/keep.sh", output)
        self.assertNotIn("scripts/delete.sh", output)
        self.assertNotIn(".github/move.yml", output)

    def test_broad_change_triggers_select_all_components(self):
        self.write(".github/workflows/ci.yml")
        self.write("scripts/helper.sh", "#!/bin/sh\ntrue\n")
        self.write("docker-compose.yml")
        self.commit()

        for trigger in ("scripts/verify", ".github/workflows/lint.yml"):
            with self.subTest(trigger=trigger):
                self.write(trigger, "key: value\n")
                output = self.assert_succeeded(self.verify("--list"))
                self.assertIn(".github/workflows/ci.yml", output)
                self.assertIn("scripts/helper.sh", output)
                self.assertIn("docker-compose.yml", output)
                self.assertIn("planned yarn app 'test'", output)
                (self.root / trigger).unlink()

    def test_secret_files_are_excluded_from_checks(self):
        self.write(".env", "SECRET=1\n")
        self.write(".env.local", "SECRET=2\n")
        self.write("secrets/app.yml", "bad: [yaml\n")
        self.write("docker-compose.yml", "services: {}\n")
        self.commit()

        output = self.assert_succeeded(self.verify("--all", "--list"))
        self.assertIn("docker-compose.yml", output)
        self.assertNotIn("secrets/app.yml", output)
        self.assertNotIn(".env", output)

    def test_extensionless_shell_hooks_are_selected(self):
        self.write(".husky/commit-msg", "#!/bin/sh\ntrue\n")
        self.write(".husky/pre-commit", "#!/bin/sh\ntrue\n")
        self.write("scripts/agent-hooks/antigravity-pretooluse", "#!/bin/sh\ntrue\n")
        self.write("scripts/agent-hooks/codex-pretooluse", "#!/bin/sh\ntrue\n")
        self.commit()

        output = self.assert_succeeded(self.verify("--all", "--list", "--check", "shell"))
        self.assertIn(".husky/commit-msg", output)
        self.assertIn(".husky/pre-commit", output)
        self.assertIn("scripts/agent-hooks/antigravity-pretooluse", output)
        self.assertIn("scripts/agent-hooks/codex-pretooluse", output)

    def test_shell_syntax_error_fails(self):
        self.write("scripts/broken.sh", "#!/bin/sh\nif true; then\n")
        self.commit()

        result = self.verify("--all", "--check", "shell")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAILED shell 'scripts/broken.sh': syntax check", result.stdout)

    @unittest.skipUnless(HAS_YAML, "PyYAML is required for YAML parser tests")
    def test_yaml_duplicate_key_fails(self):
        self.write("docker-compose.yml", "services:\n  a: 1\n  a: 2\n")
        self.commit()

        result = self.verify("--all", "--check", "yaml")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("duplicate key", result.stdout)

    def test_yarn_blocks_on_node_major_mismatch(self):
        self.write(".tool-versions", "nodejs 24.19.0\n")
        self.write("package.json", json.dumps({"scripts": {"test": "vitest", "build": "next build"}}))
        self.write("yarn.lock", "# lockfile\n")
        self.write("src/app/page.tsx", "export default function Page() { return null; }\n")
        self.commit()

        env = self.make_stub_bin(node_version="v22.14.0")
        result = self.verify("--all", "--check", "yarn", env=env)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("BLOCKED yarn app: Node.js 24.19.0 is required (.tool-versions), found v22.14.0", result.stdout)

    def test_yarn_passes_with_matching_node_and_declared_scripts(self):
        self.write(".tool-versions", "nodejs 24.19.0\n")
        self.write("package.json", json.dumps({"scripts": {"test": "vitest", "build": "next build"}}))
        self.write("yarn.lock", "# lockfile\n")
        self.write("src/app/page.tsx", "export default function Page() { return null; }\n")
        self.commit()

        env = self.make_stub_bin(node_version="v24.19.0", yarn_exit=0)
        result = self.verify("--all", "--check", "yarn", env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASSED yarn app: install (Node.js v24.19.0)", result.stdout)
        self.assertIn("PASSED yarn app 'test'", result.stdout)
        self.assertIn("PASSED yarn app 'build'", result.stdout)

    def test_yarn_fails_when_required_script_missing(self):
        self.write(".tool-versions", "nodejs 24.19.0\n")
        self.write("package.json", json.dumps({"scripts": {"test": "vitest"}}))
        self.write("yarn.lock", "# lockfile\n")
        self.commit()

        env = self.make_stub_bin(node_version="v24.19.0", yarn_exit=0)
        result = self.verify("--all", "--check", "yarn", env=env)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAILED yarn app 'build': script is not declared in package.json", result.stdout)

    def test_unknown_component_blocks(self):
        self.write("README.md", "# test\n")
        self.commit()

        result = self.verify("--all", "--component", "nonexistent")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("BLOCKED components: unknown component checks: nonexistent", result.stdout)


if __name__ == "__main__":
    unittest.main()
