---
description: Exécute les quality gates du projet (fast | standard | full) et explique les échecs
argument-hint: [fast|standard|full]
allowed-tools: Bash, Read, Grep, Glob
---

# Vérification

Niveau : `$ARGUMENTS` (défaut `standard`). `fast` = lint et format ; `standard` = + types, tests et validation compose ; `full` = + build de l'image Docker.

1. `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level <niveau>`
2. Si tout est vert, dis-le en une ligne.
3. Sinon, pour chaque gate en échec : la cause probable (fichier:ligne) et la correction proposée. **Ne corrige pas** sans que l'utilisateur le demande, sauf s'il a lancé cette commande depuis `/app-harness:implement`.
4. Si une gate est marquée SKIP (outil introuvable), indique comment l'installer.
