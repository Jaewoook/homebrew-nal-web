# homebrew-nal-web agent instructions

## Task execution approval

Before modifying any files or running any commands, including read-only commands:

1. If requirements are ambiguous or have multiple interpretations, ask clarifying questions with clear options and resolve them with the user.
2. List the files you plan to create or modify, summarize the expected scope of changes, and describe the intended inspection, verification, and operational work.
3. Wait for the user's explicit approval of that scope before making any edits or executing commands.

Approval covers the agreed scope. If the work needs to expand, explain the change and obtain explicit approval before proceeding beyond that scope. Include any planned live deployment and recovery actions in the scope you present for approval.

## Common

- Use a Git worktree for implementation.
- Implement simple, well-defined tasks in the repository when the code is unlikely to need ongoing maintenance. Use external libraries when they improve maintainability, readability, or reliability.
- Follow current syntax, supported APIs, and established patterns for the project's toolchain.
- Do not read `.env` files or similar files that contain secrets or sensitive information. Use `.env.example` or documented, non-secret fixtures (such as `.env.test`).
- Agent tool boundaries enforce this repo's policy through `scripts/agent-guard`: secret files are denied and live-infrastructure or destructive commands need explicit approval. Per-client setup is in [agent/boundaries.md](agent/boundaries.md).
- Live service changes follow the deploy → health check → rollback runbooks in [agent/rollouts.md](agent/rollouts.md).

## Web

- Use Yarn as the package manager. Pin the Node.js version in `.tool-versions`.
- Use TypeScript and React with the existing Next.js 15 App Router, Tailwind CSS, Kysely (SQLite / PostgreSQL / MySQL), and Vitest stack.
- Follow established web practices, including accessible interfaces, responsive layouts, hardened security headers/CSRF checks, and checking types, tests, and builds before completion.

## Commit messages

Before creating a commit, show the full proposed commit message to the user and wait for approval.

From the root of each worktree, use the Node.js version in `.tool-versions`, install [Gitleaks](https://github.com/gitleaks/gitleaks) (`gitleaks`), and run `yarn install --frozen-lockfile` to install the local Husky `pre-commit` (Gitleaks secret scan) and `commit-msg` (Commitlint) hooks. `gitleaks` is a required local prerequisite for committing: `.husky/pre-commit` blocks commits when `gitleaks` is missing or detects a secret, using [.gitleaks.toml](.gitleaks.toml).

Use scoped Conventional Commits in the form `type(scope): subject`. Use lowercase scopes (with `/` delimiters when hierarchical, such as `parser`, `api/builds`, `docker`, or `repo`) and mark breaking changes with a `!` before the colon or a `BREAKING CHANGE` footer. Generated merge and revert messages must also follow the convention when included in a PR. The Commitlint check validates all PR commits and the PR title when GitHub uses it as the default squash subject. Commits should be GPG signed (`git commit -S`).

## Offline verification

- Run `scripts/verify --list` to see the affected components, selected files, and planned component checks without running anything.
- Run `scripts/verify` for affected shell, YAML, and Yarn checks, or `scripts/verify --all` to check everything eligible. Use `--check shell|yaml|yarn` to run one check class. Affected mode includes branch changes since the merge base with `origin/main` when available, as well as staged, unstaged, and untracked changes. Use `--base <ref>` to compare with a different branch.
- Component checks run the `app` package's Yarn scripts (`test` and `build`, which includes Next.js type/lint validation). Use `--component app` to limit component checks explicitly; file checks are unaffected. A package is blocked when its toolchain is missing or its Node.js major version does not match `.tool-versions`.
- The verifier needs Git and Python 3.10 or later. YAML checks need PyYAML and shell checks need the script's interpreter and ShellCheck where supported. Component checks need Yarn and the Node.js major version pinned in `.tool-versions`. Exit status `1` means a check failed and `2` means a prerequisite or Git comparison blocked verification.

## Repository map

- Application source: [src/](src/) (`app/` routes & APIs, `components/`, `hooks/`, `lib/`, `types/`)
- Automated test suites: [tests/](tests/) (`unit/`, `integration/`)
- Harness scripts & tests: [scripts/](scripts/) (`verify`, `agent-guard`, `agent-hooks/`, `tests/`)
- Agent policies & runbooks: [agent/boundaries.md](agent/boundaries.md), [agent/rollouts.md](agent/rollouts.md)
- CI & repository templates: [.github/](.github/)
- Container & environment docs: [Dockerfile](Dockerfile), [docker-compose.yml](docker-compose.yml), [.env.example](.env.example), [README.md](README.md)
