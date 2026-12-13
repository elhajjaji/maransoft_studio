---
description: Opens the Studio, the graphical interface for creating applications (4-step wizard)
argument-hint: "[parent folder of the new applications]"
allowed-tools: Bash
---

Open **UtilsParc Studio** in the browser: a graphical wizard (Idea → Template → Look → Create)
in the UtilsParc design system look, which generates the application, installs the dependencies, runs the quality checks
and lists the applications already created (start, open the folder, VS Code). The interface is available in 9 languages.

1. Proposed parent folder: `$ARGUMENTS` if given, otherwise the current folder.
2. Start the server **in the background** (it runs until the task is stopped):
   `python "${CLAUDE_PLUGIN_ROOT}/studio/server.py" --open --parent "<parent folder>"`
3. Read the first output line (`UtilsParc Studio: http://127.0.0.1:<port>/`) and give the URL to the user,
   explaining that the browser opens automatically and that the Studio is only reachable from this workstation.
4. Do not create the application yourself: the user creates it in the interface. Afterwards, suggest
   `/app-harness:spec` in the new application's folder to start the first feature.

Outside Claude Code, the Studio also opens by double-clicking `studio/Studio.cmd` (Windows)
or with `python studio/server.py --open`.
