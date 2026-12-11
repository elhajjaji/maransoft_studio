#!/usr/bin/env python3
"""Affiche la stack détectée et les quality gates applicables (JSON)."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_lib import configured_gates, detect_stack, project_root, utf8_stdio  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    argv = sys.argv[1:] if argv is None else argv
    root = project_root(argv[0] if argv else None)
    info = detect_stack(root)
    info["gates"] = [asdict(g) for g in configured_gates(root)]
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
