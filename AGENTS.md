# Codex instructions for Grocery Tracker

## Project layout

- Grocery Tracker is a self-hosted receipt and purchase-history app. Python
  application code lives in `grocery_tracker/`, browser assets in `static/`,
  and regression tests in `tests/`. The declarations in `formal_logic/` are
  reference material outside the runtime path.
- Use [COMMANDS.md](COMMANDS.md) for the code map, validation commands, and
  deployment procedures. Read the matching `SKILL.md` when a project skill
under `.agents/skills/` applies.
- Keep the repository organized around lasting functionality. Reuse existing
  directories and documentation. Place any necessary one-off Codex artifacts
  in `codex/` unless the user specifies another location. Remove temporary
  artifacts before finishing. Keep generated files and backups out of the
  source tree. Preserve runtime dependencies, persistent data, and recovery
  backups.

## Git and host safety

- Inspect Git status before editing and protect existing work. When asked to
  commit, place the commit on local `main` unless the user specifies a different
  branch. Push only when explicitly requested. Never commit secrets.
- Obtain explicit authorization before accessing any Proxmox host, bare-metal
  machine, or `pv07`. Authorization must cover the specific host and task.
  This includes SSH, web consoles, APIs, jump hosts, and read-only checks.
  Permission to deploy to or troubleshoot a VM applies to that VM only.
- Obtain explicit authorization for live deployments, service restarts,
  firewall or authentication changes, and destructive storage operations.
  For an authorized deployment, follow the Git-based procedure in
  [COMMANDS.md](COMMANDS.md). Verify the target checkout's branch, status, and
  remote before building or restarting. Stop if the checkout is dirty or has
  diverged. Preserve host-local secrets and unrelated changes.
- Distinguish repository configuration from observed runtime state and label
  any inference. Verify outcomes before reporting completion.
  - Every time we make an update and deploy it, we need to update the version number and changelog without reminders

## Code and verification

- Aim to keep hand-maintained project files at 500 lines or fewer. Split
  growing files by responsibility. A hand-maintained file may exceed 600
  lines only when the user explicitly grants an exception for that file.
  Generated files, lockfiles, and binary assets are outside this line-count
  policy.
- Follow PEP 8 and use explicit type annotations. Every Python module, class,
  function, and method, including tests, needs a NumPy-style docstring without
  a `Raises` section. Start module docstrings with a concise purpose statement.
- Preserve existing receipt data, stored OCR evidence, and public interfaces
  unless the user requests a behavior change. Keep business logic separate
  from HTTP or CLI presentation. Follow the existing Typer conventions when
  changing a Python CLI.
- Every variable and parameter instantiation needs a type hint following mypy standards
- Use the locked validation commands in [COMMANDS.md](COMMANDS.md). Before
  finishing code changes, verify Ruff formatting and lint, strict mypy, the
  full pytest suite, and the frontend regressions. Report any failed or
  unverified checks explicitly.
