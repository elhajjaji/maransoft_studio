---
description: Multi-agent review (quality, security, Docker/CI) of the feature's changes
argument-hint: [git base to compare with, default main]
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, Agent
---

# Review

1. **Scope**: base = `$ARGUMENTS` or `main`. List the changed files: `git diff --name-only <base>...HEAD` plus `git status --porcelain` for uncommitted changes. Without git, use the files listed in the plan.
2. **Gates**: `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level standard`. Note the failures.
3. **Parallel reviews** (a single message, several Agent calls), giving each agent the list of files, the spec and the plan:
   - `code-reviewer`: correctness, compliance with the spec (is each AC implemented and tested? and, if the spec has a Traceability section, is each EX-nnn requirement of the specification covered?), readability, maintainability;
   - `security-reviewer`: input, authentication and authorisation, secrets, injection, personal data, dependencies;
   - `devops-engineer`, **only** if a Dockerfile, a compose file, the CI or the configuration changed;
   - `ui-engineer`, **only** if the web interface (`web/static/`, HTML, CSS, JS) changed: compliance with the UtilsParc design system, light and dark themes, accessibility.
4. **Consolidate** into `.harness/reviews/<slug>.md`: table `Severity | File:line | Finding | Proposed fix`, severities BLOCKER / MAJOR / MINOR / SUGGESTION, without duplicates. Check each BLOCKER and MAJOR yourself in the code before keeping it.
5. `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase review`.
6. Fix the BLOCKERs and MAJORs (with TDD if it is a bug), re-run the gates and mark the items handled in the review file. For a fix that changes the design, ask first.
7. Report: items fixed, items remaining, then `/app-harness:ship`.
