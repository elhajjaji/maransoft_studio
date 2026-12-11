---
name: dev-workflow
description: Cycle de développement guidé du harnais app-harness (spec → plan → implement → review → ship), fichiers .harness/ et quality gates. À utiliser quand l'utilisateur veut développer, modifier ou corriger une fonctionnalité dans un projet qui contient un dossier .harness/, ou demande où en est le développement.
---

# Cycle de développement app-harness

Un projet est **harnaché** s'il contient `.harness/`. Dans ce cas, tout travail de fonctionnalité suit ce cycle :

| Phase       | Commande                  | Livrable                         | Sortie attendue |
|-------------|---------------------------|----------------------------------|-----------------|
| spec        | `/app-harness:spec`       | `.harness/specs/<slug>.md`       | AC validés par l'utilisateur |
| plan        | `/app-harness:plan`       | `.harness/plans/<slug>.md`       | plan validé |
| implement   | `/app-harness:implement`  | code + tests, étapes cochées     | gates `standard` vertes |
| review      | `/app-harness:review`     | `.harness/reviews/<slug>.md`     | aucun BLOQUANT ou MAJEUR ouvert |
| ship        | `/app-harness:ship`       | documentation + commit           | gates `full` vertes |

`/app-harness:status` affiche l'état ; `/app-harness:verify [niveau]` lance les gates.

## Adapter le cycle à la taille du changement
- **Correction de bug** : spec courte (comportement attendu = AC), test de régression d'abord, plan d'une ou deux étapes.
- **Petit changement** (texte, configuration) : implémentation directe, puis `/app-harness:verify`. Inutile de forcer spec et plan.
- **Fonctionnalité** : cycle complet.

## Scripts (dans `${CLAUDE_PLUGIN_ROOT}/scripts`, chemin aussi annoncé en début de session)
- `harness_state.py init | show | set --phase <p> [--feature <slug>] [--note ...]`
- `run_gates.py [--level fast|standard|full] [--only <gate> ...] [--json]`
- `detect_stack.py [dossier]`
- `scaffold.py <nom> --template python-api --dest <dossier> [--description "..."] [--accent petrole|prusse|brique|prune|encre]` ; `--list` liste les templates
- Création graphique : `/app-harness:studio` (serveur local `studio/server.py`) ; à proposer à qui préfère cliquer plutôt que décrire.

## Configuration `.harness/config.json`
- `gates` : liste `{name, cmd: [...], level: fast|standard|full, timeout}`. Si elle est vide, les gates sont détectées automatiquement (Python/uv, Node, .NET, Go, Docker).
- `stop_gate` (true) / `stop_gate_level` ("standard") : le hook Stop relance les gates si des fichiers ont changé, et bloque la fin du tour en cas d'échec (3 tentatives au maximum).
- `secret_guard` (true) : le hook bloque l'écriture de secrets et de fichiers `.env`.

## Hooks actifs
- **PreToolUse** (Write/Edit) : blocage des secrets en dur et des fichiers `.env` (partout).
- **PostToolUse** (Write/Edit) : ruff format + fix sur `.py`, validation JSON, prettier si présent (projets harnachés uniquement).
- **Stop** : quality gates sur les changements (projets harnachés uniquement).
- **SessionStart** : rappel de l'état et du chemin des scripts.
