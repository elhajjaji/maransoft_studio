---
description: Revue multi-agents (qualité, sécurité, Docker/CI) des changements de la fonctionnalité
argument-hint: [base git à comparer, défaut main]
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, Agent
---

# Revue

1. **Périmètre** : base = `$ARGUMENTS` ou `main`. Liste les fichiers modifiés : `git diff --name-only <base>...HEAD` plus `git status --porcelain` pour le non commité. Sans git, utilise les fichiers listés dans le plan.
2. **Gates** : `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level standard`. Note les échecs.
3. **Revues en parallèle** (un seul message, plusieurs appels Agent), en donnant à chaque agent la liste des fichiers, la spec et le plan :
   - `code-reviewer` : exactitude, conformité à la spec (chaque AC est-il implémenté et testé ? et, si la spec a une section Traçabilité, chaque exigence EX-nnn du cahier des charges est-elle couverte ?), lisibilité, maintenabilité ;
   - `security-reviewer` : entrées, authentification et autorisation, secrets, injection, données personnelles, dépendances ;
   - `devops-engineer`, **seulement** si un Dockerfile, un fichier compose, la CI ou la configuration a changé ;
   - `ui-engineer`, **seulement** si l'interface web (`web/static/`, HTML, CSS, JS) a changé : conformité au design system UnFabric, thèmes clair et sombre, accessibilité.
4. **Consolider** dans `.harness/reviews/<slug>.md` : tableau `Gravité | Fichier:ligne | Constat | Correction proposée`, gravités BLOQUANT / MAJEUR / MINEUR / SUGGESTION, sans doublons. Vérifie toi-même chaque BLOQUANT et MAJEUR dans le code avant de le retenir.
5. `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase review`.
6. Corrige les BLOQUANT et MAJEUR (en TDD si c'est un bug), relance les gates et marque les points traités dans le fichier de revue. Pour une correction qui change la conception, demande d'abord.
7. Restitue : points corrigés, points restants, puis `/app-harness:ship`.
