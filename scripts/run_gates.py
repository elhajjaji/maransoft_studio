#!/usr/bin/env python3
"""Runs the project's quality gates (lint, format, types, tests, docker).

Usage :
    python run_gates.py [--level fast|standard|full] [--only ruff-lint pytest] [--json] [--root DIR]

Exit code 0 if all gates pass, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_lib import format_report, project_root, run_gates, utf8_stdio  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--level", choices=["fast", "standard", "full"], default="standard",
                        help="fast = lint/format, standard = + types/tests, full = + build Docker")
    parser.add_argument("--only", nargs="*", help="names of the gates to run")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--root", help="project root (default: detected)")
    args = parser.parse_args(argv)

    report = run_gates(project_root(args.root), args.level, args.only)
    print(json.dumps(asdict(report), ensure_ascii=False, indent=2) if args.json else format_report(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
