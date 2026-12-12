---
description: Prepares the delivery - full gates, documentation, conventional commit (with agreement)
argument-hint: [optional commit message]
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, AskUserQuestion
---

# Delivery

1. **Preconditions** (stop and explain if one is missing):
   - all steps of the plan are checked;
   - `.harness/reviews/<slug>.md` exists and has no open BLOCKER or MAJOR left;
   - `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level full` is green (if Docker is unavailable, say so explicitly).
2. **Documentation**: update the README (usage, configuration and new variables, endpoints) and `CHANGELOG.md` ("Unreleased" section, Keep a Changelog format) if the project has one.
3. **Commit**: propose a Conventional Commits message (`feat(<scope>): …`, body referring to the ACs). Show `git status` and the message, then **ask for confirmation** before `git add` / `git commit`. Never push (`git push`) without an explicit request. Message suggested by the user: `$ARGUMENTS`.
4. `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase done --note "<commit hash>"`.
5. Summarise what is delivered and suggest the next feature.
