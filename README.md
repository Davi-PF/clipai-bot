# `clipai-bot`

Official Discord bot for the **CLIPAÍ** development team (companion to `clipai-api` and `clipai-web`).

## Overview

`clipai-bot` automates the team's Discord task workflow across Forum channels (`#todos` → `#review` → `#done`), providing a `/task` slash command and automatic Kanban thread migration via Webhooks while keeping all Discord user-facing communication in **PT-BR**.

## Tech Stack

- **Python:** 3.12+
- **Discord SDK:** `discord.py` (`>= 2.4.0`)
- **Configuration:** `pydantic-settings` + `python-dotenv`
- **Quality & Testing:** `Ruff` (lint & format), `pytest`, `pytest-asyncio`, `pytest-cov`
- **CI/CD & Static Analysis:** GitHub Actions + SonarCloud

## Documentation

- [Product Requirements (PRD — PT-BR)](docs/PRD.md)
- [Technical Architecture](docs/ARCHITECTURE.md)
- [Git Workflow & Commit Policy](docs/GIT_WORKFLOW.md)
- [Coding Agent Guidelines](AGENTS.md)

## Local Setup

1. Create and activate a virtual environment (`.venv`):

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   *(On Linux/macOS: `python3 -m venv .venv && source .venv/bin/activate`)*

2. Install the package with development dependencies:

   ```powershell
   python -m pip install --upgrade pip
   pip install -e ".[dev]"
   ```

3. Copy `.env.example` to `.env` and fill in your Discord bot token and channel IDs:

   ```powershell
   Copy-Item .env.example .env
   ```

## Quality & Test Commands

Run these checks locally before opening a Pull Request:

```powershell
ruff check .
ruff format --check .
pytest --cov
```

To generate the XML coverage report used by SonarCloud:

```powershell
pytest --cov=app --cov-report=xml:coverage.xml --cov-report=term-missing
```

## CI & SonarCloud

The GitHub Actions workflow (`.github/workflows/ci.yml`) runs on every `push` to `main` and every `pull_request`:
- Linting and formatting check (`ruff check .` and `ruff format --check .`)
- Unit tests with branch coverage (`coverage.xml`)
- SonarCloud scan via `SonarSource/sonarqube-scan-action` (requires `SONAR_TOKEN` configured in repository secrets)
