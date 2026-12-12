# {{project_name}}: instructions for Claude

## Stack
- Python 3.12+, FastAPI, pydantic-settings; dependencies managed **only** with `uv` (`uv add`, `uv add --dev`), never `pip install`.
- Code in `src/{{package_name}}/`, tests in `tests/` (pytest). Multi-stage Docker image, non-root user.

## Commands
- Run: `uv run uvicorn {{package_name}}.main:app --reload`
- Lint/format: `uv run ruff check . --fix && uv run ruff format .`
- Types: `uv run mypy` (strict mode)
- Tests: `uv run pytest` (minimum coverage 80 %)
- Docker: `docker compose up --build`

## Conventions
- Code, identifiers and code comments in English; text shown to users in the language of the application's description.
- Full typing, no implicit `Any`; Pydantic input/output models for every route.
- Routes in `api/<domain>.py`, business logic in `services/`, data access in `repositories/`.
- Configuration through `config.Settings` (`APP_*` variables). No hard-coded secret; document every new variable in the "Configuration" section of the README.
- Tests written **before** the implementation (TDD); at least one test per acceptance criterion of the spec.

## Web interface
- Served by FastAPI from `src/{{package_name}}/web/static/` (HTML, CSS, native JS, no build), using the `/api/*` API.
- Required look: MaranSoft design system. Colours **only** through `css/tokens.css`; reuse the components of `css/app.css`.
- Auto / Light / Dark theme and banner colour through `js/theme.js`: every new screen must work in both modes.
- DOM built with `h()` (never `innerHTML` with data). Check in the browser, console without errors.

## Development cycle (app-harness plugin)
`/app-harness:spec` → `/app-harness:plan` → `/app-harness:implement` → `/app-harness:review` → `/app-harness:ship`
Specifications, plans and reviews are kept in `.harness/`. `/app-harness:status` shows where things stand.
