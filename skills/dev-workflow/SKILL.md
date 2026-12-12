---
name: dev-workflow
description: Guided development cycle of the app-harness harness (spec → plan → implement → review → ship), .harness/ files and quality gates. Use when the user wants to develop, change or fix a feature in a project that contains a .harness/ folder, or asks how the development is going.
---

# app-harness development cycle

A project is **equipped with the harness** if it contains `.harness/`. In that case, all feature work follows this cycle:

| Phase       | Command                   | Deliverable                      | Expected outcome |
|-------------|---------------------------|----------------------------------|------------------|
| spec        | `/app-harness:spec`       | `.harness/specs/<slug>.md`       | ACs approved by the user |
| plan        | `/app-harness:plan`       | `.harness/plans/<slug>.md`       | plan approved |
| implement   | `/app-harness:implement`  | code + tests, steps checked      | `standard` gates green |
| review      | `/app-harness:review`     | `.harness/reviews/<slug>.md`     | no open BLOCKER or MAJOR |
| ship        | `/app-harness:ship`       | documentation + commit           | `full` gates green |

`/app-harness:status` shows the state; `/app-harness:verify [level]` runs the gates.

## Adapting the cycle to the size of the change
- **Bug fix**: short spec (expected behaviour = AC), regression test first, plan of one or two steps.
- **Small change** (text, configuration): direct implementation, then `/app-harness:verify`. No need to force a spec and a plan.
- **Feature**: full cycle.

Code, identifiers and comments are in English; documents (spec, plan, review) and interface text follow the language of the user or of the application's description.

## Scripts (in `${CLAUDE_PLUGIN_ROOT}/scripts`, path also announced at the start of the session)
- `harness_state.py init | show | set --phase <p> [--feature <slug>] [--note ...]`
- `run_gates.py [--level fast|standard|full] [--only <gate> ...] [--json]`
- `detect_stack.py [folder]`
- `scaffold.py <name> --template python-api --dest <folder> [--description "..."] [--accent petrole|prusse|brique|prune|encre]`; `--list` lists the templates
- Graphical creation: `/app-harness:studio` (local server `studio/server.py`); suggest it to those who prefer clicking to describing.

## `.harness/config.json` configuration
- `gates`: list of `{name, cmd: [...], level: fast|standard|full, timeout}`. When empty, the gates are detected automatically (Python/uv, Node, .NET, Go, Docker).
- `stop_gate` (true) / `stop_gate_level` ("standard"): the Stop hook re-runs the gates if files changed, and blocks the end of the turn on failure (3 attempts at most).
- `secret_guard` (true): the hook blocks writing secrets and `.env` files.

## Active hooks
- **PreToolUse** (Write/Edit): blocks hard-coded secrets and `.env` files (everywhere).
- **PostToolUse** (Write/Edit): ruff format + fix on `.py`, JSON validation, prettier if present (harness projects only).
- **Stop**: quality gates on the changes (harness projects only).
- **SessionStart**: reminder of the state and of the scripts path.
