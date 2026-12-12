---
description: Analyses a specification or any scoping document (PDF, Word, Excel, PowerPoint, email, image…) and derives requirements, questions and a breakdown
argument-hint: "[files or folder; default: .harness/specs/sources/]"
allowed-tools: Bash, Read, Write, Glob, Grep, AskUserQuestion, Agent
---

# Analysing the scoping documents

Documents: $ARGUMENTS

1. **Import**: if files or a folder are given, import them (copy, Markdown extraction, index):
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/extract_doc.py" <files…> --root .`
   Without an argument, use what is already in `.harness/specs/sources/` (for example uploaded through the Studio).
   Also read the **application description** written in MaranSoft Studio, if it exists:
   `.harness/specs/besoin.md` (current version) and `.harness/specs/besoin-historique.md` (previous versions, context).
   No description and no document: ask for them, or suggest `/app-harness:spec <description>`.
2. **Analyse**: delegate to the `requirements-analyst` agent, giving it the description (if any), the list of
   documents and the status of each one (read from `INDEX.md`). It writes `.harness/specs/analyse-cdc.md`.
3. **Check** it yourself: each requirement has a source; the appendices (tables, grids) are covered;
   no "Must" requirement is missing from the breakdown.
4. **Open questions**: if questions change the scope or a business rule, ask the most important ones
   (3 at most, grouped). The others keep their default assumption; record the answers in the analysis.
5. **Phase**: `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase spec --note "requirements analysis"`.
6. **Report**: summary, requirements per priority, questions, proposed breakdown. Next step:
   `/app-harness:spec <slug of the first feature>`; the spec reuses the relevant EX.

Answer in the user's language; the documents produced follow the language of the description.
