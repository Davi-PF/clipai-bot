# Architecture — `clipai-bot`

## 1. Architectural Overview

`clipai-bot` is built on Python 3.12+ using `discord.py` (`>= 2.4.0`) with a modular **Cog-based architecture**. Each Discord capability is isolated into a dedicated Cog under `app/cogs/`, while business rules, Discord payload transformations, and external integrations live in pure or easily mockable service/helper modules under `app/services/` and `app/core/`.

**Design principles:**
- **Thin Cogs, testable services:** Cogs handle Discord event/command wiring and PT-BR interaction responses; domain logic (tag mapping, transition rules, in-memory attachment cloning, anti-loop coordination) is extracted into small single-purpose functions to keep cognitive complexity low for SonarCloud and maximize unit test coverage.
- **Stateless worker model:** No local database or disk persistence is required for the MVP; configuration is injected entirely through validated environment variables (`pydantic-settings`).
- **Extensibility by isolation:** Post-MVP features (interactive status buttons, `/pendentes`, GitHub webhook alerts in `#logs`, `clipai-api` `/health` monitor) plug in as independent Cogs/services without modifying the core bot bootstrap.

---

## 2. Project Directory Layout

Files marked **(Sprint 0)** exist in the initial repository foundation; files marked **(Sprint 1+)** are planned targets for subsequent sprints.

```text
clipai-bot/
├── .github/
│   ├── workflows/
│   │   └── ci.yml                   # (Sprint 0) Ruff, pytest + coverage.xml, SonarCloud
│   └── pull_request_template.md     # (Sprint 0) PR checklist
├── app/
│   ├── __init__.py                  # (Sprint 0) Package marker
│   ├── bot.py                       # (Sprint 1+) Bot subclass, Cog loader, entrypoint
│   ├── cogs/
│   │   ├── __init__.py              # (Sprint 0) Cogs package marker
│   │   ├── tasks.py                 # (Sprint 1+) /task command & on_thread_update Kanban migration
│   │   ├── clips.py                 # Community clip commands (/clipe-aleatorio, /top, /recentes, /link)
│   │   ├── pending.py               # (Post-MVP) /pendentes command
│   │   └── monitoring.py            # (Post-MVP) clipai-api /health & #logs alerts
│   ├── core/
│   │   ├── __init__.py              # (Sprint 0) Exports Settings & get_settings
│   │   ├── config.py                # (Sprint 0) Pydantic Settings validation
│   │   └── task_id.py               # (Sprint 1+) Stateless sequential [000001] ID generator
│   └── services/
│       ├── __init__.py              # Services package marker
│       ├── forum_migration.py       # (Sprint 1+) Forum tag mapping, attachments, webhook helpers
│       ├── clipai_client.py         # Async httpx client for clipai-api endpoints
│       └── clip_embeds.py           # CLIPAÍ (#2EB886) embed builders and formatters
├── docs/
│   ├── PRD.md                       # (Sprint 0) Product requirements & Discord permissions (PT-BR)
│   ├── ARCHITECTURE.md              # (Sprint 0) Technical architecture & deployment guide
│   └── GIT_WORKFLOW.md              # (Sprint 0) Branching, Conventional Commits & merge policy
├── tests/
│   ├── test_config.py               # (Sprint 0) Unit tests for configuration loading & validation
│   ├── test_clipai_client.py        # Unit tests for async ClipaiApiClient
│   ├── test_clips_cog.py            # Unit tests for ClipsCog commands and interactive Views
│   └── ...                          # (Sprint 1+) Unit tests for services and Cogs
├── .env.example                     # (Sprint 0) Environment variable template
├── .gitignore                       # (Sprint 0) Python, venv, coverage & Sonar exclusions
├── AGENTS.md                        # (Sprint 0) Permanent rules for coding agents
├── pyproject.toml                   # (Sprint 0) Dependencies, Ruff & pytest/coverage config
├── README.md                        # (Sprint 0) Project overview & local setup
└── sonar-project.properties         # (Sprint 0) SonarCloud configuration
```

### Planned Extensibility Map

| Module / Cog | Phase | Responsibility |
| :--- | :--- | :--- |
| `app/core/config.py` | Sprint 0 | Validated settings via `pydantic-settings` (`SecretStr`, distinct forum IDs). |
| `app/core/task_id.py` | Sprint 1+ | Stateless sequential `[000001]` task ID recovery, formatting, and `asyncio.Lock` reservation. |
| `app/bot.py` | Sprint 1 | Custom `commands.Bot` subclass, logging setup, `setup_hook()` Cog discovery, guild command sync. |
| `app/cogs/tasks.py` + `app/services/forum_migration.py` | Sprint 1 | `/task` slash command with `#todos` tag autocomplete and `on_thread_update` forum migration. |
| `app/cogs/clips.py` + `app/services/clipai_client.py` + `app/services/clip_embeds.py` | Community Integration | `/clipe-aleatorio`, `/top`, `/recentes`, and `/link` commands connected to `clipai-api`. |
| `app/cogs/tasks.py` (Views) | Post-MVP (v1.1+) | Persistent `discord.ui.View` buttons (`Review`, `Recheck`, `Done`) on forum posts. |
| `app/cogs/pending.py` | Post-MVP (v1.1+) | `/pendentes` slash command aggregating open threads from `#todos` and `#review`. |
| `app/cogs/monitoring.py` | Post-MVP (v1.1+) | Background `tasks.loop` polling `clipai-api` `/health` and posting status/GitHub CI alerts to `#logs`. |

---

## 3. Forum Migration Flow via Webhook (`#todos` → `#review` → `#done`)

When a tag is added to a thread in `#todos` or `#review`, `on_thread_update(before, after)` executes the following pipeline:

```mermaid
sequenceDiagram
    autonumber
    participant U as Developer (Discord)
    participant D as Discord Gateway
    participant C as TasksCog (on_thread_update)
    participant L as Anti-Loop Set (In-Memory)
    participant M as MigrationService
    participant S as Source Thread (#todos / #review)
    participant T as Target Forum (#review / #done)
    participant W as Target Forum Webhook

    U->>D: Adds "review" or "done" tag to thread
    D->>C: Dispatch on_thread_update(before, after)
    C->>C: Guard checks (parent forum, tag diff, not archived/locked)
    C->>L: Check & acquire after.id (sync, before first await)
    alt Thread already migrating
        L-->>C: Already in set -> abort early
    else Lock acquired
        C->>M: migrate_thread(after, target_forum)
        M->>S: Fetch starter message & chronological history
        M->>S: Download starter attachments into BytesIO
        M->>M: Map non-trigger tags by case-insensitive name (max 5)
        M->>T: create_thread(name, content, files, applied_tags)
        T-->>M: Return new_thread
        M->>T: Fetch or create managed bot Webhook
        loop For each non-system comment (oldest_first=True)
            M->>S: Download comment attachments into BytesIO
            M->>W: send(content, files, username, avatar_url, thread=new_thread)
        end
        M->>S: Send PT-BR redirect notice with new_thread.jump_url
        M->>S: edit(archived=True, locked=True)
        M-->>C: Migration complete
        C->>L: Release after.id in finally block
    end
```

### Key Implementation Safeguards (Sprint 1 Reference)

1. **Managed Webhook Reuse:** Query `target_forum.webhooks()` and reuse an existing webhook owned by the bot (`webhook.user == bot.user`) before creating a new one, respecting Discord's 15-webhook-per-channel limit.
2. **In-Memory Attachment Re-Upload:** Read attachments via `await attachment.read()` into `io.BytesIO` and construct fresh `discord.File(fp, filename=attachment.filename, spoiler=attachment.is_spoiler())` instances. Never copy `cdn.discordapp.com` URLs as plain text because signed URLs expire.
3. **Mention Suppression:** Webhook replays pass `allowed_mentions=discord.AllowedMentions.none()` so migrating historical comments never pings team members again.
4. **Resilient Closure Order:** Post the PT-BR redirect message containing `new_thread.jump_url` **before** calling `await source_thread.edit(archived=True, locked=True)`.
5. **Title Preservation:** `_create_migrated_thread()` copies `source_thread.name` via `truncate_title(source_thread.name)` verbatim without calling `TaskIdGenerator` or duplicating any existing `[000001]` prefix.

---

## 4. Stateless Sequential Task IDs (`[000001]`)

Because `clipai-bot` runs without an external database and targets ephemeral container/worker hosts (such as Discloud and Railway), sequential task numbers are recovered directly from Discord forum channels via `app/core/task_id.py`:

1. **Format & Discord Length Cap:**
   - Task titles are formatted as `[{id:06d}] {titulo}` (e.g., `[000001] Corrigir player`), using a 9-character prefix for 6-digit IDs.
   - `format_task_title()` caps the raw title to `100 - len(prefix)` (91 characters for 6-digit IDs) so the final thread name never exceeds Discord's 100-character limit.
2. **Lazy Recovery Across All Kanban Forums:**
   - On the first `/task` reservation (`_initialized == False`), `TaskIdGenerator` scans both active (`forum.threads`) and archived (`forum.archived_threads(limit=None)`) threads across `FORUM_TODOS_ID`, `FORUM_REVIEW_ID`, and `FORUM_DONE_ID`.
   - Thread names are matched against `^\[(\d+)\]` (`extract_task_id()`). Legacy threads without a leading bracketed number are ignored; if none exist, the counter initializes at `0` so the first numbered task receives `[000001]`.
3. **Concurrency & Failure Consistency (`asyncio.Lock` + `reserve_id`):**
   - `TaskIdGenerator.reserve_id()` is an `async` context manager protected by `asyncio.Lock`, ensuring concurrent `/task` invocations serialize initialization and receive strictly unique sequential IDs.
   - `_last_id` is committed **only after** `todos_forum.create_thread(...)` succeeds inside the `with` block; if Discord thread creation raises an exception, `_last_id` remains unchanged and no ID gap or inconsistent state occurs.

---

## 5. In-Memory Anti-Loop & Concurrency Mechanism

Discord can emit multiple `on_thread_update` events in rapid succession (for example, when multiple tags are toggled quickly, or when the bot itself edits/archives the source thread during closure). To prevent duplicate migrations or feedback loops:

1. **Synchronous Lock Acquisition (before first `await`):**
   - Maintain an in-memory `set[int]` (e.g., `_migrating_threads: set[int]`) on the Cog/service.
   - Check `if after.id in self._migrating_threads: return` and immediately execute `self._migrating_threads.add(after.id)` **synchronously** before yielding to the event loop (`await`). Because `asyncio` runs on a single-threaded event loop, checking and inserting prior to the first `await` is atomic and race-free.
   - Always release `self._migrating_threads.discard(after.id)` inside a `try ... finally` block.
2. **State & Tag Diff Guards:**
   - Ignore events where `before.applied_tags == after.applied_tags`.
   - Ignore threads where `after.archived` or `after.locked` is already `True`.
   - Ignore threads whose `parent_id` is not a valid source forum for the detected trigger tag (e.g., a thread already in `#done`, or already in `#review` when `review` is present).
   - Compute newly added tags (`added_tag_names = {t.name.casefold() for t in after.applied_tags} - {t.name.casefold() for t in before.applied_tags}`) so only an explicit transition tag addition triggers migration.

---

## 6. Community Clips Integration (`app/cogs/clips.py`)

Community clip discovery commands are isolated in `app/cogs/clips.py` so they remain completely decoupled from the internal Kanban workflow in `app/cogs/tasks.py`:

- **Async HTTP Client (`app/services/clipai_client.py`):** Uses `httpx.AsyncClient` with a 10-second timeout (`DEFAULT_TIMEOUT_SECONDS = 10.0`) and translates timeouts, network errors, and 4xx/5xx responses into safe `ClipaiApiError` subclasses without leaking tokens or internal URLs.
- **Commands & Interactive Views:**
  - `/clipe-aleatorio [jogo]`: Calls `GET /api/v1/clips/random` and attaches `RandomClipView` (`🎲 Outro clipe`), passing `exclude_id` on button clicks to avoid repeating the current clip.
  - `/top [jogo]`: Calls `GET /api/v1/clips?sort=popular&period=7d&limit=5` (with `page_size=5`) and formats a Top 5 medal-ranked embed.
  - `/recentes`: Replies ephemerally (`ephemeral=True`). When `CLIPAI_BOT_API_KEY` is configured, it queries `GET /api/v1/bot/users/{discord_id}/recent-views` with header `X-Bot-Api-Key`. If the user's Discord account is unlinked (`404`), returns no items, or the key is absent, it falls back to a bounded in-memory per-user `deque(maxlen=10)` recording clips drawn via the bot.
  - `/link`: Sends a CLIPAÍ-branded (`#2EB886`) embed for **CLIPAÍ Desktop** with `DesktopDownloadView` link buttons (`CLIPAI_DESKTOP_DOWNLOAD_URL` and `CLIPAI_WEB_URL`).
- **Embed Builders (`app/services/clip_embeds.py`):** Pure formatting helpers keep `ClipsCog` thin and cognitive complexity low for SonarCloud.

---

## 7. Environment Variables

All runtime configuration is loaded and validated at startup by `app/core/config.py` using `pydantic-settings` (with `python-dotenv` / `.env` support for local development).

### Required (MVP — Sprint 0+)

| Variable | Type | Validation | Description |
| :--- | :--- | :--- | :--- |
| `DISCORD_TOKEN` | `SecretStr` | Non-empty, masked in logs/repr | Discord bot token from Developer Portal. |
| `GUILD_ID` | `int` | `> 0` (Discord Snowflake) | Target CLIPAÍ Discord server ID (used for fast guild slash command sync). |
| `FORUM_TODOS_ID` | `int` | `> 0`, distinct from other forums | Channel ID of the `#todos` forum. |
| `FORUM_REVIEW_ID` | `int` | `> 0`, distinct from other forums | Channel ID of the `#review` forum. |
| `FORUM_DONE_ID` | `int` | `> 0`, distinct from other forums | Channel ID of the `#done` forum. |

### Community Clips & `clipai-api` Integration

| Variable | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `CLIPAI_API_URL` | `str` | `https://api.clipaitv.com.br` | Base URL of `clipai-api` (validated `http://` or `https://`, trailing slash stripped). |
| `CLIPAI_WEB_URL` | `str` | `https://clipaitv.com.br` | Public CLIPAÍ Web URL used to build `/c/{slug}` links and buttons. |
| `CLIPAI_DESKTOP_DOWNLOAD_URL` | `str` | `https://github.com/Davi-PF/clipai-desktop/releases/latest` | Download URL for CLIPAÍ Desktop used by `/link`. |
| `CLIPAI_BOT_API_KEY` | `SecretStr` | `""` (empty) | Optional shared secret sent in the `X-Bot-Api-Key` header for `/api/v1/bot/users/{discord_id}/recent-views`. |

### Planned Optional Variables (Post-MVP — v1.1+)

| Variable | Phase | Description |
| :--- | :--- | :--- |
| `LOGS_CHANNEL_ID` | Post-MVP | Text channel ID for `#logs` (GitHub PR/CI notifications and API alerts). |
| `CLIPAI_API_HEALTH_URL` | Post-MVP | Healthcheck URL of `clipai-api` (e.g., `https://api.../health`). |
| `HEALTHCHECK_INTERVAL_SECONDS` | Post-MVP | Polling interval for `clipai-api` health monitoring. |
| `GITHUB_WEBHOOK_SECRET` | Post-MVP | HMAC secret if receiving GitHub webhooks directly. |

### CI/CD Secrets (GitHub Actions)

| Secret | Scope | Description |
| :--- | :--- | :--- |
| `SONAR_TOKEN` | GitHub Actions | Token used by `SonarSource/sonarqube-scan-action` to publish analysis and `coverage.xml` to SonarCloud. |

---

## 8. Worker Deployment Readiness (Discloud / Railway / Container Platforms)

`clipai-bot` is designed to run as a long-lived **background worker** (not an HTTP web server) on ephemeral hosts and container platforms such as Discloud and Railway:

- **Runtime:** Python `>= 3.12` (`.venv` locally; standard `pip install .` in container/Nixpacks builds).
- **Start Command (Sprint 1+):** `python -m app.bot`
- **No Inbound Port Required (MVP):** Communication with Discord happens over an outbound WebSocket Gateway connection (`discord.py`).
- **Configuration Injection:** Platform environment variables (Railway Variables) are read natively by `pydantic-settings` without needing a `.env` file in production (`SettingsConfigDict` ignores absent `.env`).
- **Graceful Shutdown:** `discord.py`'s `bot.run()` / `async with bot:` handles `SIGINT` and `SIGTERM`, cleanly closing the WebSocket gateway and `aiohttp` client session when a worker restarts or redeploys.
- **Health Visibility:** Structured logging to `stdout`/`stderr` ensures container log collectors capture startup, command sync, and migration errors cleanly.

---

## 9. Discloud Deployment

`clipai-bot` includes root configuration files for deploying the bot to **Discloud**:

- `discloud.config` defines the bot runtime settings (`TYPE=bot`, `MAIN=main.py`, `NAME=clipai-bot`, `RAM=100`, `AUTORESTART=true`, `VERSION=latest`).
- `requirements.txt` lists only the production dependencies extracted from `pyproject.toml` (excluding development tools such as `ruff` and `pytest`).

### Upload `.zip` Package Contents

- **Include in the `.zip`:**
  - `main.py`
  - `app/`
  - `discloud.config`
  - `requirements.txt`
  - Local `.env` (included **only** in the Discloud upload archive; never commit `.env` to Git)
- **Exclude from the `.zip`:**
  - `.venv/`
  - `.git/`
  - `tests/`
  - `__pycache__/`

> **Security note:** Both `.env` and `*.zip` are ignored in `.gitignore` so secrets and deployment archives are never committed to the repository.
