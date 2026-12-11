---
description: Produit le plan d'implémentation TDD de la fonctionnalité en cours (agent planner)
argument-hint: [slug de la fonctionnalité]
allowed-tools: Bash, Read, Write, Glob, Grep, Agent
---

# Plan d'implémentation

1. Détermine la fonctionnalité : `$ARGUMENTS` sinon `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" show`. Lis `.harness/specs/<slug>.md` ; s'il n'existe pas, propose `/app-harness:spec`.
2. Délègue à l'agent **planner** en lui donnant le chemin de la spec, la stack (`python "${CLAUDE_PLUGIN_ROOT}/scripts/detect_stack.py"`) et les conventions de `CLAUDE.md`.
3. Écris le résultat dans `.harness/plans/<slug>.md`, au format :

```markdown
# Plan : <titre>
## Approche                       (choix d'architecture et alternatives écartées, 5 lignes max)
## Étapes
- [ ] 1. <résultat observable> — tests : <fichiers de test> — code : <fichiers> — couvre AC-x
- [ ] 2. …
## Matrice AC → tests
## Risques et points d'attention  (migrations, données existantes, sécurité, performance)
## Hors plan                      (ce qui est volontairement reporté)
```

   Règles : étapes petites (≤ 1 h chacune), ordonnées pour garder l'application verte à chaque étape, chaque étape commençant par un test qui échoue.
4. `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase plan`.
5. Présente le plan et **attends la validation** avant `/app-harness:implement`.
