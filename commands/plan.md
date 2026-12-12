---
description: Produces the TDD implementation plan of the current feature (planner agent)
argument-hint: [feature slug]
allowed-tools: Bash, Read, Write, Glob, Grep, Agent
---

# Implementation plan

1. Determine the feature: `$ARGUMENTS`, otherwise `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" show`. Read `.harness/specs/<slug>.md`; if it does not exist, suggest `/app-harness:spec`.
2. Delegate to the **planner** agent, giving it the path of the spec, the stack (`python "${CLAUDE_PLUGIN_ROOT}/scripts/detect_stack.py"`) and the conventions of `CLAUDE.md`.
3. Write the result to `.harness/plans/<slug>.md`, in this format (headings in the language of the spec):

```markdown
# Plan: <title>
## Approach                       (architecture choice and rejected alternatives, 5 lines max)
## Steps
- [ ] 1. <observable result> — tests: <test files> — code: <files> — covers AC-x
- [ ] 2. …
## AC → tests matrix
## Risks and points of attention  (migrations, existing data, security, performance)
## Out of plan                    (what is deliberately postponed)
```

   Rules: small steps (≤ 1 h each), ordered to keep the application green at each step, each step starting with a failing test.
4. `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase plan`.
5. Present the plan and **wait for approval** before `/app-harness:implement`.
