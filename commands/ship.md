---
description: Prépare la livraison - gates complètes, documentation, commit conventionnel (sur accord)
argument-hint: [message de commit optionnel]
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, AskUserQuestion
---

# Livraison

1. **Préconditions** (stoppe et explique si l'une manque) :
   - toutes les étapes du plan sont cochées ;
   - `.harness/reviews/<slug>.md` existe et ne contient plus de BLOQUANT ni de MAJEUR ouvert ;
   - `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level full` est vert (si Docker est indisponible, le signaler explicitement).
2. **Documentation** : mets à jour le README (usage, configuration et nouvelles variables, endpoints) et `CHANGELOG.md` (section « Non publié », format Keep a Changelog) si le projet en a un.
3. **Commit** : propose un message Conventional Commits (`feat(<portée>): …`, corps qui renvoie aux AC). Montre `git status` et le message, puis **demande confirmation** avant `git add` / `git commit`. Ne pousse jamais (`git push`) sans demande explicite. Message suggéré par l'utilisateur : `$ARGUMENTS`.
4. `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase done --note "<hash du commit>"`.
5. Résume ce qui est livré et propose la prochaine fonctionnalité.
