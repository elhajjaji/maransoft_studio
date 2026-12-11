---
description: Affiche l'état du cycle de dev (fonctionnalité, phase, avancement du plan, gates)
allowed-tools: Bash, Read
---

Exécute `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" show` et restitue le résultat tel quel, suivi d'une ligne sur la prochaine action recommandée. Si le projet n'est pas harnaché, propose `/app-harness:new-app` (nouveau projet) ou `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" init` (projet existant).
