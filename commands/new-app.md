---
description: Crée une nouvelle application (Python/FastAPI + Docker par défaut) et l'équipe du harnais
argument-hint: <nom de l'application> [type ou description courte]
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, AskUserQuestion, Agent
---

# Nouvelle application

Demande : $ARGUMENTS

Scripts du harnais : `${CLAUDE_PLUGIN_ROOT}/scripts` (s'il n'est pas résolu, utilise le chemin annoncé par `[app-harness]` en début de session).

## 1. Cadrer
- Si l'utilisateur préfère une interface graphique (ou ne sait pas par où commencer), propose `/app-harness:studio` : même résultat, via un assistant en 4 étapes dans le navigateur.
- Si le nom manque, ou si le type d'application n'est pas clair, pose **une seule** question groupée (AskUserQuestion) : nom, type (API web, worker/batch, CLI, front + API), base de données (aucune, PostgreSQL, SQLite), dossier cible.
- Liste les templates : `python "${CLAUDE_PLUGIN_ROOT}/scripts/scaffold.py" --list`.

## 2. Générer
- **Application web Python** (cas par défaut) : API FastAPI + interface interactive au visuel du design system UnFabric, avec sélecteur de thème ; voir le skill `ui-design-system`.
  `python "${CLAUDE_PLUGIN_ROOT}/scripts/scaffold.py" "<nom>" --template python-api --dest "<dossier>"`
  (ajoute `--docker-prefix <préfixe>` si l'utilisateur en demande un, ex. `hgs` : noms Docker `hgs-<slug>`)
- **Autre stack, sans template** : crée la structure à la main en suivant le skill `project-conventions` (même niveau d'exigence : lint, types, tests, Dockerfile multi-stage non root, CI), puis exécute `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" --root "<dossier>" init` et renseigne les commandes de vérification dans `.harness/config.json` (clé `gates`).

## 3. Installer et vérifier
Dans le dossier créé :
1. `git init` (si ce n'est pas déjà un dépôt) ;
2. `uv lock && uv sync` (projet Python) ;
3. `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level standard` : tout doit être vert. Corrige sinon ;
4. si Docker tourne : `python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level full --only docker-build`.

## 4. Compléments demandés
Pour une base de données, un cache ou un reverse proxy, délègue à l'agent `devops-engineer` (services docker-compose, healthchecks, volumes, variables documentées dans le README) et à `planner` si une couche d'accès aux données est nécessaire (SQLAlchemy 2 + Alembic par défaut).

## 5. Restituer
Si un navigateur est pilotable, lance l'app (`uv run uvicorn <package>.main:app`) et contrôle la page d'accueil en thème clair et sombre. Résume en quelques lignes : dossier, stack, résultat des gates, URL et commandes pour lancer l'app, et la suite : `/app-harness:spec <première fonctionnalité>`. Ne commite rien sans accord explicite.
