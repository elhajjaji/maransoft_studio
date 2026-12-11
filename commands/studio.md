---
description: Ouvre le Studio, l'interface graphique de création d'applications (assistant en 4 étapes)
argument-hint: "[dossier parent des nouvelles applications]"
allowed-tools: Bash
---

Ouvre **UnFabric Studio** dans le navigateur : un assistant graphique (Nommer → Choisir → Configurer → Créer)
au visuel du design system UnFabric, qui génère l'application, installe les dépendances, lance les contrôles qualité et liste
les applications déjà créées (lancer, ouvrir le dossier, VS Code).

1. Dossier parent proposé : `$ARGUMENTS` s'il est fourni, sinon le dossier courant.
2. Lance le serveur **en arrière-plan** (il tourne jusqu'à l'arrêt de la tâche) :
   `python "${CLAUDE_PLUGIN_ROOT}/studio/server.py" --open --parent "<dossier parent>"`
3. Lis la première ligne de sortie (`UnFabric Studio : http://127.0.0.1:<port>/`) et donne l'URL à l'utilisateur
   en précisant que le navigateur s'ouvre automatiquement et que le Studio n'est accessible que depuis ce poste.
4. Ne crée pas l'application toi-même : l'utilisateur la crée dans l'interface. Ensuite, propose
   `/app-harness:spec` dans le dossier de la nouvelle application pour démarrer la première fonctionnalité.

Hors de Claude Code, le Studio s'ouvre aussi par double-clic sur `studio/Studio.cmd` (Windows)
ou avec `python studio/server.py --open`.
