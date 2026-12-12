# {{project_name}}

Python web application (FastAPI) managed with [uv](https://docs.astral.sh/uv/) and delivered as a Docker image.
Interactive interface in the MaranSoft design system: topic register, instant search and filters, creation and edit record, clickable lifecycle, log, Auto / Light / Dark theme and a choice of banner colour.

## Getting started

```bash
uv sync                                   # installs the dependencies (including dev)
uv run uvicorn {{package_name}}.main:app --reload
# Interface: http://127.0.0.1:8000/      API: http://127.0.0.1:8000/docs
```

Shortcuts: `/` search, `N` new topic, `←` `→` browse "Featured", `Esc` close.

With Docker:

```bash
docker compose up --build
```

## Configuration

Environment variables (`APP_` prefix), also read from a local, uncommitted `.env` file:

| Variable          | Default | Role                                  |
|-------------------|---------|---------------------------------------|
| `APP_ENVIRONMENT` | `dev`   | `dev`, `test` or `prod`               |
| `APP_LOG_LEVEL`   | `INFO`  | log level (`DEBUG`, `INFO`, ...)      |
| `APP_DEMO_DATA`   | `true`  | loads demo topics                     |

Data is stored in memory (lost on restart). To persist it, replace `services/subjects.py` with a SQLAlchemy repository and add PostgreSQL (`devops-engineer` agent).

Every new variable must be added to this table.

## Quality

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest
```

This project is equipped with the **app-harness** Claude Code plugin: see `CLAUDE.md`.
