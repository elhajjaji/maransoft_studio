---
description: Implements the plan step by step with TDD (red → green → refactor) and quality gates
argument-hint: [step number | all]
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, Agent
---

# TDD implementation

Target: `$ARGUMENTS` (default: the next unchecked step; `all` = all remaining steps).

First: `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase implement`, then read the spec and the plan of the current feature. Without an approved plan, stop and suggest `/app-harness:plan`.

For **each** step:
1. **Red**: write the test(s) first (you can delegate to the `test-engineer` agent, giving it the step and the targeted ACs). Run them and confirm they **fail for the right reason**.
2. **Green**: write the minimal code that makes them pass, following `CLAUDE.md` and the `project-conventions` skill.
3. **Refactor**: clean up without changing the behaviour; the tests stay green.
4. **Gates**: `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level standard`. Fix until green.
5. **Track**: check the step in `.harness/plans/<slug>.md` (`- [x]`) and note any deviation from the plan under the step.

Rules:
- Never change a test to make it pass without explaining why the test was wrong.
- If a step reveals a design problem, stop and propose a plan update rather than improvising.
- Dependencies: `uv add <package>` (or the stack's equivalent), never a global install.
- Code, identifiers and comments in English; user-facing text in the language of the description.
- A step that touches the interface: follow the `ui-design-system` skill (or delegate to the `ui-engineer` agent) and check the screen in the browser, in light **and** dark theme, with an error-free console.
- The harness hooks format and lint each changed file, and re-check the gates at the end of the turn.

At the end: summarise the steps done, the gate results and the next step (`/app-harness:review`).
