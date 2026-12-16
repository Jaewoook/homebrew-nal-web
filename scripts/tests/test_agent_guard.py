import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "agent-guard"
CODEX_ADAPTER = ROOT / "agent-hooks" / "codex-pretooluse"
ANTIGRAVITY_ADAPTER = ROOT / "agent-hooks" / "antigravity-pretooluse"


def run(program, payload, text_input=None):
    if program.suffix == ".py" or program.name.endswith(".py"):
        argv = [sys.executable, str(program)]
    else:
        argv = [str(program)]
    if payload is not None:
        argv.append(json.dumps(payload))
    return subprocess.run(
        argv,
        input=text_input if text_input is not None else "",
        text=True,
        capture_output=True,
    )


def guard(payload):
    result = run(GUARD, None, text_input=json.dumps(payload))
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


class AgentGuardPolicyTest(unittest.TestCase):
    def test_secret_files_are_denied_for_read_and_write(self):
        for tool in ("read", "write"):
            for path in (
                ".env",
                "/repo/.env",
                ".env.local",
                ".env.production",
                "config/secrets/app.yaml",
                "credentials.json",
                "id_rsa",
                "certs/server.pem",
                "certs/server.key",
                "~/.netrc",
            ):
                with self.subTest(tool=tool, path=path):
                    verdict = guard({"tool": tool, "text": path})
                    self.assertEqual(verdict["decision"], "deny")
                    self.assertIn("secret", verdict["reason"])

    def test_env_fixtures_and_examples_are_allowed(self):
        for path in (".env.example", "sub/env.example", ".env.test", "tests/.env.test"):
            with self.subTest(path=path):
                self.assertEqual(guard({"tool": "read", "text": path})["decision"], "allow")

    def test_benign_paths_are_allowed(self):
        for path in ("docker-compose.yml", "src/app/page.tsx", "README.md"):
            with self.subTest(path=path):
                self.assertEqual(guard({"tool": "read", "text": path})["decision"], "allow")

    def test_live_infrastructure_commands_ask(self):
        commands = [
            "docker compose up -d",
            "docker compose -f docker-compose.yml restart homebrew-nal-web",
            "docker-compose down",
            "docker push homebrew-nal-web:latest",
            "manage-service restart homebrew-nal",
            "./scripts/deploy prod",
            "bash deploy.sh",
            "gh release create v1.0.0",
            "kubectl apply -f app.yaml",
            "helm upgrade app ./chart",
            "ansible-playbook site.yml",
            "aws s3 ls",
            "terraform apply",
            "git push --force origin main",
            "git push -f",
            "git reset --hard HEAD~1",
            "sudo systemctl restart nginx",
            "rm -rf data/backups",
        ]
        for command in commands:
            with self.subTest(command=command):
                verdict = guard({"tool": "command", "text": command})
                self.assertEqual(verdict["decision"], "ask", command)
                self.assertTrue(verdict["reason"])

    def test_secret_file_in_command_is_denied(self):
        for command in (
            "cat .env",
            "cp .env /tmp/env.bak",
            "source .env.local && yarn dev",
        ):
            with self.subTest(command=command):
                self.assertEqual(guard({"tool": "command", "text": command})["decision"], "deny")

    def test_env_example_and_test_in_command_are_allowed(self):
        for command in (
            "diff -u .env.example docs/env.txt",
            "bash scripts/check.sh tests/.env.test",
        ):
            with self.subTest(command=command):
                self.assertEqual(guard({"tool": "command", "text": command})["decision"], "allow")

    def test_benign_commands_are_allowed(self):
        for command in (
            "yarn test",
            "yarn build",
            "docker compose config --quiet",
            "docker build -t homebrew-nal-web:test .",
            "git push origin chore/harness",
            "git status",
            "rm .next/trace",
            "python3 -m unittest discover -s scripts/tests",
            "grep -rn TODO src/",
        ):
            with self.subTest(command=command):
                self.assertEqual(guard({"tool": "command", "text": command})["decision"], "allow")

    def test_malformed_input_fails_closed(self):
        result = run(GUARD, None, text_input="not json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["decision"], "deny")

    def test_unknown_tools_are_allowed(self):
        self.assertEqual(guard({"tool": "other", "text": "anything"})["decision"], "allow")


@unittest.skipIf(shutil.which("python3") is None, "python3 is required for the adapters")
class CodexAdapterTest(unittest.TestCase):
    def test_deny_passes_through_as_codex_deny(self):
        event = {
            "tool_name": "Bash",
            "tool_input": {"command": "cat .env"},
        }
        result = run(CODEX_ADAPTER, None, text_input=json.dumps(event))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("secret", output["hookSpecificOutput"]["permissionDecisionReason"])

    def test_ask_becomes_deny_with_approval_guidance(self):
        event = {
            "tool_name": "Bash",
            "tool_input": {"command": "docker compose up -d"},
        }
        result = run(CODEX_ADAPTER, None, text_input=json.dumps(event))
        output = json.loads(result.stdout)
        self.assertEqual(output["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("approval", output["hookSpecificOutput"]["permissionDecisionReason"])

    def test_allow_prints_nothing(self):
        event = {"tool_name": "Bash", "tool_input": {"command": "yarn test"}}
        result = run(CODEX_ADAPTER, None, text_input=json.dumps(event))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "")

    def test_apply_patch_paths_are_checked(self):
        event = {
            "tool_name": "apply_patch",
            "tool_input": {"command": "*** Begin Patch\n*** Update File: .env\n-old\n+new\n*** End Patch"},
        }
        result = run(CODEX_ADAPTER, None, text_input=json.dumps(event))
        output = json.loads(result.stdout)
        self.assertEqual(output["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_malformed_event_fails_open_to_codex(self):
        result = run(CODEX_ADAPTER, None, text_input="not json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "")


@unittest.skipIf(shutil.which("python3") is None, "python3 is required for the adapters")
class AntigravityAdapterTest(unittest.TestCase):
    def test_deny_maps_to_deny(self):
        event = {
            "toolCall": {"name": "read_file", "args": {"Path": ".env"}},
            "hookEventName": "PreToolUse",
        }
        result = run(ANTIGRAVITY_ADAPTER, None, text_input=json.dumps(event))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["decision"], "deny")

    def test_ask_maps_to_force_ask(self):
        event = {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "docker compose up -d"},
            },
            "hookEventName": "PreToolUse",
        }
        result = run(ANTIGRAVITY_ADAPTER, None, text_input=json.dumps(event))
        output = json.loads(result.stdout)
        self.assertEqual(output["decision"], "force_ask")
        self.assertIn("docker compose", output["reason"])

    def test_allow_maps_to_empty_object(self):
        event = {
            "toolCall": {"name": "write_file", "args": {"Path": "src/app/page.tsx"}},
            "hookEventName": "PreToolUse",
        }
        result = run(ANTIGRAVITY_ADAPTER, None, text_input=json.dumps(event))
        self.assertEqual(json.loads(result.stdout), {})

    def test_malformed_event_fails_open(self):
        result = run(ANTIGRAVITY_ADAPTER, None, text_input="not json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {})


if __name__ == "__main__":
    unittest.main()
