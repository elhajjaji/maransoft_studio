---
description: Writes the specification of a feature with testable acceptance criteria
argument-hint: <description, slug from the analysis, or path of a document (specification, PDF, Word, Excel…)>
allowed-tools: Bash, Read, Write, Glob, Grep, AskUserQuestion, Agent
---

# Specification

Requested feature: $ARGUMENTS

0. **Document input**: the request can be a description, a slug from the breakdown in `.harness/specs/analyse-cdc.md`, or one or more documents of any type.
   - Document given and not yet analysed: first run the `/app-harness:analyze` flow (import with `extract_doc.py`, then the `requirements-analyst` agent).
   - If `analyse-cdc.md` exists: the spec reuses **the EX-nnn requirements** of the targeted feature, its rules and its assumptions; do not contradict the analysis without saying so.
1. **Understand the existing code**: read `CLAUDE.md`, the README and the modules concerned (targeted Glob/Grep, no exhaustive exploration).
2. **Clarify**: if an ambiguity changes the scope (business rule, roles, personal data, volumes), ask at most 3 grouped questions. Otherwise, make explicit assumptions.
3. **Choose a short kebab-case slug** (e.g. `export-cases-csv`).
4. **Write** `.harness/specs/<slug>.md` with exactly these sections (headings and text in the language of the request or the description):

```markdown
# <Title>
## Context and goal             (the problem, for whom, why now)
## Scope                        (explicitly included / excluded)
## User journey                 (steps, roles)
## Acceptance criteria          (AC-1, AC-2… in Given / When / Then format, each verifiable by a test)
## Rules and data               (validations, fields, formats, statuses)
## Non-functional requirements  (security, personal data protection, performance, logging, accessibility)
## Assumptions and open questions
## Traceability                 (if a requirements analysis exists: table EX-nnn | ACs covered; each EX of the feature has at least one AC)
```

5. **Record the phase**: `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase spec --feature <slug>`.
6. **Report**: show the summary of the ACs and ask for approval. Do not move on to the plan without agreement; the next step is `/app-harness:plan`.
