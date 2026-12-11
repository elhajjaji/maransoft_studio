---
description: Implémente le plan étape par étape en TDD (rouge → vert → refactor) avec quality gates
argument-hint: [numéro d'étape | all]
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, Agent
---

# Implémentation TDD

Cible : `$ARGUMENTS` (par défaut : la prochaine étape non cochée ; `all` = toutes les étapes restantes).

Préalable : `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase implement`, puis lis la spec et le plan de la fonctionnalité courante. Sans plan validé, arrête-toi et propose `/app-harness:plan`.

Pour **chaque** étape :
1. **Rouge** : écris d'abord le ou les tests (tu peux déléguer à l'agent `test-engineer` en lui passant l'étape et les AC visés). Lance-les et constate qu'ils **échouent pour la bonne raison**.
2. **Vert** : écris le code minimal qui les fait passer, en respectant `CLAUDE.md` et le skill `project-conventions`.
3. **Refactor** : nettoie sans changer le comportement ; les tests restent verts.
4. **Gates** : `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level standard`. Corrige jusqu'au vert.
5. **Tracer** : coche l'étape dans `.harness/plans/<slug>.md` (`- [x]`) et note tout écart au plan sous l'étape.

Règles :
- Ne modifie jamais un test pour le faire passer sans expliquer pourquoi le test était faux.
- Si une étape révèle un problème de conception, arrête-toi et propose une mise à jour du plan plutôt que d'improviser.
- Dépendances : `uv add <paquet>` (ou l'équivalent de la stack), jamais d'installation globale.
- Étape touchant l'interface : suis le skill `ui-design-system` (ou délègue à l'agent `ui-engineer`) et vérifie l'écran dans le navigateur, en thème clair **et** sombre, console sans erreur.
- Les hooks du harnais formatent et lintent chaque fichier modifié, et revérifient les gates en fin de tour.

À la fin : résume les étapes faites, le résultat des gates et la suite (`/app-harness:review`).
