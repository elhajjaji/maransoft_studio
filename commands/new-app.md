---
description: Creates a new application (Python/FastAPI + Docker by default) and equips it with the harness
argument-hint: <application name> [type or short description]
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, AskUserQuestion, Agent
---

# New application

Request: $ARGUMENTS

Harness scripts: `${CLAUDE_PLUGIN_ROOT}/scripts` (if it is not resolved, use the path announced by `[app-harness]` at the start of the session).

## 1. Scope
- If the user prefers a graphical interface (or does not know where to start), suggest `/app-harness:studio`: same result, through a 4-step wizard in the browser.
- If the name is missing, or the type of application is unclear, ask **a single** grouped question (AskUserQuestion): name, type (web API, worker/batch, CLI, front end + API), database (none, PostgreSQL, SQLite), target folder.
- List the templates: `python "${CLAUDE_PLUGIN_ROOT}/scripts/scaffold.py" --list`.

## 2. Generate
- **Python web application** (default case): FastAPI API + interactive interface in the MaranSoft design system look, with a theme selector; see the `ui-design-system` skill.
  `python "${CLAUDE_PLUGIN_ROOT}/scripts/scaffold.py" "<name>" --template python-api --dest "<folder>"`
  (add `--docker-prefix <prefix>` if the user asks for one, e.g. `hgs`: Docker names `hgs-<slug>`)
- **Other stack, without a template**: create the structure by hand following the `project-conventions` skill (same level of rigour: lint, types, tests, multi-stage non-root Dockerfile, CI), then run `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" --root "<folder>" init` and fill in the check commands in `.harness/config.json` (`gates` key).

## 3. Install and check
In the created folder:
1. `git init` (if it is not already a repository);
2. `uv lock && uv sync` (Python project);
3. `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level standard`: everything must be green. Fix otherwise;
4. if Docker is running: `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level full --only docker-build`.

## 4. Requested additions
For a database, a cache or a reverse proxy, delegate to the `devops-engineer` agent (docker-compose services, healthchecks, volumes, variables documented in the README) and to `planner` if a data-access layer is needed (SQLAlchemy 2 + Alembic by default).

## 5. Report
If a browser can be driven, start the app (`uv run uvicorn <package>.main:app`) and check the home page in light and dark theme. Summarise in a few lines: folder, stack, gate results, URL and commands to start the app, and the next step: `/app-harness:spec <first feature>`. Commit nothing without explicit agreement.
