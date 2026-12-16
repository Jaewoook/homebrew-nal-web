# Agent boundaries

Coding agents (Codex, Antigravity, OpenCode) share one policy engine,
`scripts/agent-guard`, wired into each client's tool boundary:

- **deny** reads/writes of secret material: `.env*` files (except the
  committed `.env.example` and `.env.test` fixtures), `secrets/`,
  `credentials*`, `id_rsa*`, `*.pem`, `*.key`, `.netrc` — including shell
  commands that name them;
- **ask** before live-infrastructure or destructive commands:
  `docker compose up/down/restart/stop/rm`, `docker push`,
  `manage-service`, deploy scripts, `gh release`, `kubectl`/`helm`/`ansible`,
  cloud CLIs (`aws`, `gcloud`, `az`, `terraform`, …), `git push --force`,
  `git reset --hard`, `sudo`, `rm -rf`;
- **allow** everything else (including offline read-only commands such as
  `docker compose config` and `scripts/verify`).

The guard reads one JSON object on stdin (`{"tool": "read|write|command|other", "text": ...}`)
and prints `{"decision": "allow|ask|deny", "reason": ...}`. Malformed input
fails closed with `deny`.

## Codex

Codex acts only on `deny` at `PreToolUse` (`ask` is not yet supported), so
the adapter converts `ask` into a deny whose reason tells the human to run
or approve the command themselves.

Add to `~/.codex/hooks.json` (user scope; project hooks also work in
trusted projects as `.codex/hooks.json`):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash|apply_patch|Edit|Write|mcp__.*",
        "hooks": [
          {
            "type": "command",
            "command": "/Users/jaewookahn/repos/homebrew-nal-web/scripts/agent-hooks/codex-pretooluse",
            "timeout": 20,
            "statusMessage": "homebrew-nal-web agent boundary check"
          }
        ]
      }
    ]
  }
}
```

Then start Codex and run `/hooks` once to review and trust the hook; edits
to the command require re-trusting. The adapter finds the guard next to
itself; set `HOMEBREW_NAL_WEB_AGENT_GUARD` (or `NAL_AGENT_GUARD`) to point
elsewhere.

## Antigravity

Workspace hooks load from the repo's `.agents/hooks.json` automatically for
the App, CLI, and ACP-based IDE integrations — no per-machine setup. The
adapter maps `deny` → `deny` and `ask` → `force_ask` (always prompts,
ignoring cached permissions). Inspect loaded hooks with `/hooks` in the CLI.

## OpenCode

The plugin mirrors the policy at the permission boundary (`evaluate` hook
escalates to `ask`/`deny`) plus a `tool.execute.before` backstop for
auto-allowed tools. Install globally:

```sh
mkdir -p ~/.config/opencode/plugins
cp scripts/agent-hooks/opencode-guard.ts ~/.config/opencode/plugins/
```

The plugin defaults the guard path to
`/Users/jaewookahn/repos/homebrew-nal-web/scripts/agent-guard`; override
with the `HOMEBREW_NAL_WEB_AGENT_GUARD` environment variable.

## Tests

```sh
python3 -m unittest scripts.tests.test_agent_guard  # or: discover -s scripts/tests
```

Adapters are exercised with real payload shapes from each client's hook
documentation.
