---
description: Rédige la spécification d'une fonctionnalité avec des critères d'acceptation testables
argument-hint: <description, slug issu de l'analyse, ou chemin d'un document (CDC, PDF, Word, Excel…)>
allowed-tools: Bash, Read, Write, Glob, Grep, AskUserQuestion, Agent
---

# Spécification

Fonctionnalité demandée : $ARGUMENTS

0. **Entrée documentaire** : la demande peut être une description, un slug du découpage de `.harness/specs/analyse-cdc.md`, ou un ou plusieurs documents de tout type.
   - Document fourni et pas encore analysé : lance d'abord le flux `/app-harness:analyze` (import avec `extract_doc.py`, puis agent `requirements-analyst`).
   - Si `analyse-cdc.md` existe : la spec reprend **les exigences EX-nnn** de la fonctionnalité visée, ses règles et ses hypothèses ; ne contredis pas l'analyse sans le signaler.
1. **Comprendre l'existant** : lis `CLAUDE.md`, le README et les modules concernés (Glob/Grep ciblés, pas d'exploration exhaustive).
2. **Clarifier** : si une ambiguïté change le périmètre (règle métier, rôles, données personnelles, volumétrie), pose au maximum 3 questions groupées. Sinon, fais des hypothèses explicites.
3. **Choisir un slug** court en kebab-case (ex. `export-dossiers-csv`).
4. **Écrire** `.harness/specs/<slug>.md` avec exactement ces sections :

```markdown
# <Titre>
## Contexte et objectif        (le problème, pour qui, pourquoi maintenant)
## Périmètre                   (inclus / exclu explicitement)
## Parcours utilisateur        (étapes, rôles)
## Critères d'acceptation      (AC-1, AC-2… au format Étant donné / Quand / Alors, chacun vérifiable par un test)
## Règles et données           (validations, champs, formats, statuts)
## Exigences non fonctionnelles (sécurité, protection des données personnelles, performance, journalisation, accessibilité)
## Hypothèses et questions ouvertes
## Traçabilité                 (si une analyse de CDC existe : tableau EX-nnn | AC couverts ; chaque EX de la fonctionnalité a au moins un AC)
```

5. **Enregistrer la phase** : `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase spec --feature <slug>`.
6. **Restituer** : affiche le résumé des AC et demande la validation. Ne passe pas au plan sans accord ; la suite est `/app-harness:plan`.
