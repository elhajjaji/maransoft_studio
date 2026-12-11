# {{project_name}} : consignes pour Claude

## Stack
- Python 3.12+, FastAPI, pydantic-settings ; dépendances gérées **uniquement** avec `uv` (`uv add`, `uv add --dev`), jamais `pip install`.
- Code dans `src/{{package_name}}/`, tests dans `tests/` (pytest). Image Docker multi-stage, utilisateur non root.

## Commandes
- Lancer : `uv run uvicorn {{package_name}}.main:app --reload`
- Lint/format : `uv run ruff check . --fix && uv run ruff format .`
- Types : `uv run mypy` (mode strict)
- Tests : `uv run pytest` (couverture minimale 80 %)
- Docker : `docker compose up --build`

## Conventions
- Typage complet, pas de `Any` implicite ; modèles d'entrée/sortie Pydantic pour chaque route.
- Routes dans `api/<domaine>.py`, logique métier dans `services/`, accès données dans `repositories/`.
- Configuration via `config.Settings` (variables `APP_*`). Aucun secret en dur ; documenter toute nouvelle variable dans la section « Configuration » du README.
- Tests écrits **avant** l'implémentation (TDD) ; au moins un test par critère d'acceptation de la spec.

## Interface web
- Servie par FastAPI depuis `src/{{package_name}}/web/static/` (HTML, CSS, JS natif, sans build), consommant l'API `/api/*`.
- Visuel imposé : design system UnFabric. Couleurs **uniquement** via `css/tokens.css` ; réutiliser les composants de `css/app.css`.
- Thème Auto / Clair / Sombre et couleur du bandeau via `js/theme.js` : tout nouvel écran doit fonctionner dans les deux modes.
- DOM construit avec `h()` (jamais `innerHTML` avec des données). Vérifier dans le navigateur, console sans erreur.

## Cycle de développement (plugin app-harness)
`/app-harness:spec` → `/app-harness:plan` → `/app-harness:implement` → `/app-harness:review` → `/app-harness:ship`
Spécifications, plans et revues sont conservés dans `.harness/`. `/app-harness:status` affiche où on en est.
