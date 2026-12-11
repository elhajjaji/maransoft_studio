---
description: Déploie l'application avec Docker Compose et la teste (santé, interface, API) ; --down pour l'arrêter
argument-hint: "[port souhaité | --down]"
allowed-tools: Bash, Read
---

# Déploiement et test de fumée

Argument : $ARGUMENTS

1. **Préconditions** : `docker info` répond (sinon, demander de démarrer Docker Desktop et s'arrêter) ;
   les gates `standard` sont vertes (`python "${CLAUDE_PLUGIN_ROOT}/scripts/run_gates.py" --level standard`).
2. **Arrêt** : si l'argument est `--down`, lance `python "${CLAUDE_PLUGIN_ROOT}/scripts/deploy.py" --down` et arrête-toi.
3. **Déployer** : `python "${CLAUDE_PLUGIN_ROOT}/scripts/deploy.py" --port <port, défaut 8000>`.
   Le script construit l'image, démarre le service (`docker compose up -d --build --wait`) sur le premier port libre,
   attend `/health`, puis teste la page d'accueil, `/openapi.json` et chaque route GET de l'API.
   Le rapport est écrit dans `.harness/last_deploy.json`. Le nom du projet Compose est `<docker_prefix>-<dossier>`
   si `.harness/config.json` définit `docker_prefix` (ex. `hgs-suivi-rh`), sinon le nom du dossier.
4. **En cas d'échec** : lis `docker compose -p <projet> logs --tail 80`, diagnostique, corrige (en TDD s'il s'agit
   d'un bug applicatif), relance. Ne masque jamais un test en échec.
5. **Recette fonctionnelle** : pour une fonctionnalité qui vient d'être livrée, déroule ses critères d'acceptation
   sur l'instance déployée (appels HTTP, ou navigateur si un outil de navigation est disponible) et rends compte
   AC par AC.
6. **Restituer** : URL, durée, tableau des contrôles, commande d'arrêt (`/app-harness:deploy --down`).
