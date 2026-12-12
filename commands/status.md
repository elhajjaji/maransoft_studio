---
description: Shows the state of the development cycle (feature, phase, plan progress, gates)
allowed-tools: Bash, Read
---

Run `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" show` and report the result as is, followed by one line on the next recommended action. If the project is not equipped with the harness, suggest `/app-harness:new-app` (new project) or `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" init` (existing project).
