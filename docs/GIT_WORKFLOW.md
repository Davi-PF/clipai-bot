# Git Workflow & Commit Policy — `clipai-bot`

## 1. Branching Model (GitHub Flow)

We follow **GitHub Flow**:

- **`main` is always stable and deployable.**
- Direct commits to `main` are **prohibited after Sprint 0**.
- All work must be developed on short-lived branches created from an up-to-date `main` and integrated via Pull Request after CI (`ruff` + `pytest` + SonarCloud) passes.

### Branch Naming Conventions

Use lowercase, hyphen-separated (`kebab-case`) branch names with one of the following prefixes:

| Prefix | When to Use | Example |
| :--- | :--- | :--- |
| `feat/` | New features, commands, Cogs, or services | `feat/task-command` |
| `fix/` | Bug fixes and edge-case corrections | `fix/migration-empty-starter` |
| `refactor/` | Code restructuring without behavior changes | `refactor/extract-tag-mapper` |
| `docs/` | Documentation updates (`docs/`, `README.md`, `AGENTS.md`) | `docs/update-architecture` |
| `chore/` | Tooling, CI/CD, dependencies, maintenance | `chore/bump-discord-py` |
| `test/` | Adding or improving tests without production changes | `test/migration-edge-cases` |

---

## 2. Atomic Commits & Conventional Commits

Every commit must be **atomic** (one logical, self-contained change that keeps tests and linters passing) and follow **Conventional Commits** in **English**.

### Format

```text
<type>(<scope>): <imperative summary>

[optional body explaining why]
```

- **Allowed types:** `feat`, `fix`, `refactor`, `docs`, `chore`, `test`, `ci`, `style`, `perf`.
- **Allowed scopes:**
  - `bot` — Bot client, entrypoint (`app/bot.py`), Cog loading, lifecycle
  - `tasks` — `/task` command, thread migration, forum/webhook services
  - `config` — Settings, environment variables, `.env.example`
  - `ci` — GitHub Actions workflows, SonarCloud configuration, PR templates
  - `deps` — `pyproject.toml` dependencies and toolchain versions
  - `docs` — `docs/`, `README.md`, `AGENTS.md`
  - `test` — Unit/integration tests and fixtures

### Rules for Good Commit Messages

- Write in **English**, imperative mood, lowercase summary, no trailing period, <= 72 characters on the header line.
- Keep commits small enough that each one has a single clear responsibility.

**Examples (Good):**
- `feat(tasks): add forum tag mapper with case-insensitive matching`
- `feat(tasks): implement /task slash command with tag autocomplete`
- `fix(tasks): guard against concurrent on_thread_update migrations`
- `test(config): validate distinct forum channel IDs`
- `ci(ci): add ruff, pytest coverage, and sonarcloud workflow`

**Examples (Avoid):**
- `wip` / `fixes` / `update code` (not descriptive, non-conventional)
- `feat: implement entire bot and tests and ci` (non-atomic)
- `feat(tasks): adiciona comando /task` (commit messages must be in English)

---

## 3. Pull Requests & Merge Policy

1. Open a Pull Request against `main` using `.github/pull_request_template.md`.
2. Ensure all automated checks pass before requesting/completing merge:
   - `ruff check .`
   - `ruff format --check .`
   - `pytest --cov`
   - SonarCloud Quality Gate
3. **Merge strategy — Preserve atomic commits:**
   - Use **Rebase and merge** (preferred) or **Create a merge commit**.
   - **Do NOT use Squash and merge** on PRs with multiple intentional atomic commits, so commit history on `main` stays granular and bisectable.
4. Delete the feature branch after merging.
