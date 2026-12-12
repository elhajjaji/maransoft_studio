#!/usr/bin/env python3
"""Manages the development cycle state (.harness/state.json).

Usage :
    python harness_state.py init                       # equips an existing project
    python harness_state.py show [--json]              # current state + next step
    python harness_state.py set --phase plan [--feature slug] [--note "..."]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_lib import (  # noqa: E402
    NEXT_STEP, PHASES, detect_stack, harness_enabled, init_harness, last_gates,
    load_state, project_root, set_phase, utf8_stdio,
)


def cmd_show(root: Path, as_json: bool) -> int:
    if not harness_enabled(root):
        print(f"Project without harness: {root}\n→ python harness_state.py init  (or /app-harness:new-app)")
        return 1
    state = load_state(root)
    gates = last_gates(root)
    if as_json:
        print(json.dumps({"root": str(root), "state": state, "last_gates": gates,
                          "next": NEXT_STEP.get(state.get("phase"))}, ensure_ascii=False, indent=2))
        return 0
    feature, phase = state.get("feature"), state.get("phase")
    print(f"Project       : {root}")
    print(f"Feature       : {feature or '—'}")
    print(f"Phase         : {phase or '—'}   ({' → '.join(PHASES)})")
    if feature:
        for kind in ("specs", "plans", "reviews"):
            f = root / ".harness" / kind / f"{feature}.md"
            print(f"  {kind:<8}: {f.relative_to(root) if f.exists() else 'absent'}")
        plan = root / ".harness" / "plans" / f"{feature}.md"
        if plan.exists():
            text = plan.read_text(encoding="utf-8")
            done, todo = text.count("- [x]"), text.count("- [ ]")
            if done + todo:
                print(f"  progress: {done}/{done + todo} plan steps")
    if gates:
        status = "OK" if gates.get("ok") else "FAILED"
        failed = [r["name"] for r in gates.get("results", []) if not r.get("ok")]
        print(f"Last gates ({gates.get('level')}): {status}" + (f" — {', '.join(failed)}" if failed else ""))
    print(f"Next step: {NEXT_STEP.get(phase)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", help="project root (default: detected)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="creates .harness/ in the project")
    p_show = sub.add_parser("show", help="shows the state")
    p_show.add_argument("--json", action="store_true")
    p_set = sub.add_parser("set", help="changes the phase")
    p_set.add_argument("--phase", required=True, choices=PHASES)
    p_set.add_argument("--feature", help="feature slug (kebab-case)")
    p_set.add_argument("--note")
    args = parser.parse_args(argv)

    root = project_root(args.root)
    if args.cmd == "init":
        hdir = init_harness(root)
        print(f"Harness initialised: {hdir}")
        print(f"Detected stack: {json.dumps(detect_stack(root), ensure_ascii=False)}")
        return 0
    if args.cmd == "show":
        return cmd_show(root, args.json)
    if not harness_enabled(root):
        init_harness(root)
    state = set_phase(root, args.phase, args.feature, args.note)
    print(f"Phase = {state['phase']} | feature = {state.get('feature')} | next: {NEXT_STEP.get(state['phase'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
