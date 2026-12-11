#!/usr/bin/env python3
"""Hook Stop : empêche de terminer un tour si les quality gates échouent.

Actif seulement si le projet est harnaché et "stop_gate" n'est pas false.
Ne relance les gates que si des fichiers ont changé depuis la dernière exécution,
et abandonne après MAX_BLOCKS blocages consécutifs pour éviter toute boucle.
"""

from __future__ import annotations

import json
import sys

from _bootstrap import SCRIPTS_DIR  # noqa: F401
from harness_lib import (
    HARNESS_DIR, format_report, harness_enabled, last_gates, load_config, newest_source_mtime,
    project_root, read_hook_input, run_gates, utf8_stdio,
)

MAX_BLOCKS = 3
COUNTER_FILE = "stop_gate.json"


def main() -> int:
    utf8_stdio()
    data = read_hook_input()
    root = project_root(data.get("cwd"))
    if not harness_enabled(root):
        return 0
    cfg = load_config(root)
    if cfg.get("stop_gate", True) is False:
        return 0

    previous = last_gates(root) or {}
    if newest_source_mtime(root) <= float(previous.get("at", 0)):
        return 0  # rien n'a changé depuis la dernière vérification

    counter_path = root / HARNESS_DIR / COUNTER_FILE
    try:
        blocks = json.loads(counter_path.read_text(encoding="utf-8")).get("blocks", 0)
    except (OSError, ValueError):
        blocks = 0
    if not data.get("stop_hook_active"):
        blocks = 0

    report = run_gates(root, cfg.get("stop_gate_level", "standard"))
    if report.ok or blocks >= MAX_BLOCKS:
        counter_path.write_text(json.dumps({"blocks": 0}), encoding="utf-8")
        if not report.ok:
            print(f"[app-harness] Gates toujours en échec après {MAX_BLOCKS} tentatives : arrêt autorisé, "
                  "signale-le à l'utilisateur.", file=sys.stderr)
        return 0

    counter_path.write_text(json.dumps({"blocks": blocks + 1}), encoding="utf-8")
    print(
        "[app-harness] Les quality gates échouent après tes modifications. Corrige-les avant de terminer, "
        "ou explique pourquoi c'est hors périmètre.\n\n" + format_report(report),
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
