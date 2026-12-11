---
name: project-conventions
description: Conventions de code et d'infrastructure du harnais pour les applications Python, Docker et les autres stacks (structure, typage, tests, configuration, sécurité, Dockerfile, CI). À utiliser lors de la création d'une application, de l'ajout d'un module, d'un service Docker, ou quand on demande « comment structurer » dans un projet harnaché.
---

# Conventions des applications

## Python (stack par défaut)
- **Outillage** : uv (`uv add`, `uv add --dev`, `uv run`), ruff (lint + format, longueur de ligne 100), mypy strict, pytest + pytest-cov (≥ 80 %).
- **Structure** (layout `src/`) :
  ```
  src/<pkg>/
    main.py            # create_app() : assemblage uniquement
    config.py          # Settings (pydantic-settings, préfixe APP_)
    api/<domaine>.py   # routes FastAPI : validation, mapping HTTP, aucune logique métier
    services/          # logique métier, pure et testable
    repositories/      # accès aux données (SQLAlchemy 2), aucune règle métier
    models/ | schemas/ # ORM et contrats Pydantic séparés
  tests/               # miroir de src/, conftest.py pour les fixtures
  ```
- **Code** : annotations partout ; fonctions de 50 lignes au plus ; exceptions métier typées, converties en réponses HTTP par un handler unique ; `logging` avec contexte, jamais de `print` ; immutabilité par défaut (modèles Pydantic `frozen` pour les objets valeur).
- **Base de données** : SQLAlchemy 2 (style typé `Mapped[...]`), Alembic pour toute évolution de schéma (une migration par changement, réversible), sessions injectées par dépendance FastAPI.
- **Configuration** : uniquement via `Settings` ; variables documentées dans la section « Configuration » du README ; aucun secret dans le code, les tests ou la CI.

## Docker
- Dockerfile multi-stage (build avec uv, runtime slim), tag de base épinglé, utilisateur non root, `HEALTHCHECK`, `.dockerignore` strict.
- docker-compose pour le développement : healthchecks, `depends_on` sur `service_healthy`, volumes nommés, `env_file` optionnel.
- Une image = un processus. Les migrations passent par une commande dédiée (`docker compose run --rm api alembic upgrade head`).

## Autres stacks (sans template)
Même niveau d'exigence ; renseigne les gates correspondantes dans `.harness/config.json` :
| Stack | Lint / format | Types | Tests |
|-------|---------------|-------|-------|
| Node / TypeScript | eslint + prettier | `tsc --noEmit` | vitest ou jest |
| .NET | `dotnet format --verify-no-changes` | build `-warnaserror` | xUnit |
| Go | `gofmt -l`, `go vet` | (compilation) | `go test ./...` |

## Sécurité, toutes stacks
Validation de toutes les entrées aux frontières, requêtes paramétrées, contrôle d'autorisation au niveau de l'objet, pas de données personnelles dans les logs, dépendances à jour (`uvx pip-audit` / `npm audit`).
