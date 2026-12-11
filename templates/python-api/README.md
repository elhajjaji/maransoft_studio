# {{project_name}}

Application web Python (FastAPI) gérée avec [uv](https://docs.astral.sh/uv/) et livrée en image Docker.
Interface interactive au visuel du design system UnFabric : registre de sujets, recherche et filtres instantanés, fiche de création et modification, cycle de vie cliquable, journal, thème Auto / Clair / Sombre et couleur du bandeau au choix.

## Démarrer

```bash
uv sync                                   # installe les dépendances (dont dev)
uv run uvicorn {{package_name}}.main:app --reload
# Interface : http://127.0.0.1:8000/      API : http://127.0.0.1:8000/docs
```

Raccourcis : `/` rechercher, `N` nouveau sujet, `←` `→` parcourir « À la une », `Échap` fermer.

Avec Docker :

```bash
docker compose up --build
```

## Configuration

Variables d'environnement (préfixe `APP_`), lues aussi depuis un fichier `.env` local non versionné :

| Variable          | Défaut | Rôle                                 |
|-------------------|--------|--------------------------------------|
| `APP_ENVIRONMENT` | `dev`  | `dev`, `test` ou `prod`              |
| `APP_LOG_LEVEL`   | `INFO` | niveau de log (`DEBUG`, `INFO`, ...) |
| `APP_DEMO_DATA`   | `true` | charge des sujets de démonstration   |

Les données sont stockées en mémoire (perdues au redémarrage). Pour les persister, remplacer `services/subjects.py` par un repository SQLAlchemy et ajouter PostgreSQL (agent `devops-engineer`).

Toute nouvelle variable doit être ajoutée à ce tableau.

## Qualité

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest
```

Ce projet est équipé du plugin Claude Code **app-harness** : voir `CLAUDE.md`.
