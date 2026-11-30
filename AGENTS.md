# AGENTS.md — Permanent Coding Agent Guidelines

These rules apply permanently to every AI coding agent and contributor working in `clipai-bot`.

## 1. Read Documentation Before Coding

Before writing or modifying any code, read:
- `docs/PRD.md` — Locked product scope (MVP vs. Post-MVP), Kanban migration business rules, and Discord permissions.
- `docs/ARCHITECTURE.md` — Cog/service layout, webhook migration sequence, anti-loop lock design, and environment variables.
- `docs/GIT_WORKFLOW.md` — Branching, atomic Conventional Commits, and PR merge rules.

Never implement Post-MVP features inside MVP tasks unless explicitly requested.

## 2. Git & Branching Discipline

- **Never commit directly to `main` after Sprint 0.** Always work on an appropriately prefixed branch (`feat/`, `fix/`, `refactor/`, `docs/`, `chore/`, `test/`).
- Make **atomic commits** using Conventional Commits in **English** with the project's allowed scopes: `bot`, `tasks`, `config`, `ci`, `deps`, `docs`, `test`.
- Never push, force-push, or commit secrets/`.env` files.

## 3. Language Rules

- **English:** All Python identifiers, module/class/function names, docstrings, inline comments, technical documentation (`docs/ARCHITECTURE.md`, `docs/GIT_WORKFLOW.md`, `README.md`, `AGENTS.md`), and commit messages.
- **Brazilian Portuguese (PT-BR):** All Discord user-facing text — slash command names/descriptions (where localized), option descriptions, feedback/error messages, embed titles/descriptions, redirect notices, and fallback post text.

## 4. Architecture & SonarCloud Code Quality

- Keep Cogs (`app/cogs/`) thin; place domain rules and Discord payload helpers in `app/services/` or `app/core/`.
- **Keep cognitive and cyclomatic complexity low** so SonarCloud Quality Gate passes cleanly:
  - Prefer small, single-purpose functions and early returns over deep nesting.
  - Avoid duplicated logic; extract shared helpers.
  - Keep McCabe complexity within the Ruff limit (`max-complexity = 10`).
- Use type annotations on all functions, methods, and public attributes (`Python 3.12+` syntax).

## 5. Testing Requirements

- **Every new Cog, service, helper, or config field must include unit tests** under `tests/` using `pytest` and `pytest-asyncio`.
- Mock Discord gateway/HTTP objects (`discord.Thread`, `discord.ForumChannel`, `discord.Webhook`, `discord.Interaction`); tests must run completely offline without a real Discord token or local `.env` file.
- Maintain high branch/line coverage (`coverage.xml` is uploaded to SonarCloud in CI).

## 6. Tooling & Security Discipline

- Use the project virtual environment (`.venv`) for all installs and checks — **never** run global `pip install`.
- Before finishing any task, run and verify zero errors for:
  1. `ruff check .`
  2. `ruff format --check .`
  3. `pytest --cov`
- Store tokens/credentials with `pydantic.SecretStr`; never log raw tokens or embed credentials in source files.
