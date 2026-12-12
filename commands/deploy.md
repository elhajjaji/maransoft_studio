---
description: Deploys the application with Docker Compose and tests it (health, interface, API); --down to stop it
argument-hint: "[preferred port | --down]"
allowed-tools: Bash, Read
---

# Deployment and smoke test

Argument: $ARGUMENTS

1. **Preconditions**: `docker info` answers (otherwise ask to start Docker Desktop and stop);
   the `standard` gates are green (`python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level standard`).
2. **Stop**: if the argument is `--down`, run `python "${CLAUDE_PLUGIN_ROOT}/scripts/deploy.py" --down` and stop.
3. **Deploy**: `python "${CLAUDE_PLUGIN_ROOT}/scripts/deploy.py" --port <port, default 8000>`.
   The script builds the image, starts the service (`docker compose up -d --build --wait`) on the first free port,
   waits for `/health`, then tests the home page, `/openapi.json` and each GET route of the API.
   The report is written to `.harness/last_deploy.json`. The Compose project name is `<docker_prefix>-<folder>`
   when `.harness/config.json` defines `docker_prefix` (e.g. `hgs-hr-tracking`), otherwise the folder name.
4. **On failure**: read `docker compose -p <project> logs --tail 80`, diagnose, fix (with TDD if it is an
   application bug), run again. Never hide a failing test.
5. **Functional acceptance**: for a feature that was just delivered, walk through its acceptance criteria
   on the deployed instance (HTTP calls, or a browser if a browsing tool is available) and report
   AC by AC.
6. **Report**: URL, duration, table of checks, stop command (`/app-harness:deploy --down`).
