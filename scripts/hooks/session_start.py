#!/usr/bin/env python3
"""SessionStart hook: injects the harness state into the context (stdout)."""

from __future__ import annotations

import sys

from _bootstrap import SCRIPTS_DIR
from harness_lib import NEXT_STEP, harness_enabled, last_gates, load_state, project_root, read_hook_input, utf8_stdio


def main() -> int:
    utf8_stdio()
    data = read_hook_input()
    root = project_root(data.get("cwd"))
    scripts = SCRIPTS_DIR.as_posix()
    lines = [f"[app-harness] Harness scripts: {scripts} (run_gates.py, harness_state.py, scaffold.py, detect_stack.py)."]
    if harness_enabled(root):
        state = load_state(root)
        phase = state.get("phase")
        lines.append(
            f"[app-harness] Project with harness. Feature: {state.get('feature') or 'none'}; "
            f"phase: {phase or '—'}; next step: {NEXT_STEP.get(phase)}."
        )
        gates = last_gates(root)
        if gates and not gates.get("ok"):
            failed = ", ".join(r["name"] for r in gates.get("results", []) if not r.get("ok"))
            lines.append(f"[app-harness] Warning: last quality gates failing ({failed}).")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
