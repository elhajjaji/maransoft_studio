---
description: Runs the project's quality gates (fast | standard | full) and explains the failures
argument-hint: [fast|standard|full]
allowed-tools: Bash, Read, Grep, Glob
---

# Verification

Level: `$ARGUMENTS` (default `standard`). `fast` = lint and format; `standard` = + types, tests and compose validation; `full` = + Docker image build.

1. `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level <level>`
2. If everything is green, say so in one line.
3. Otherwise, for each failing gate: the probable cause (file:line) and the proposed fix. **Do not fix** unless the user asks, except when this command was run from `/app-harness:implement`.
4. If a gate is marked SKIP (tool not found), explain how to install it.
