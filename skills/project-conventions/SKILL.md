---
name: project-conventions
description: Code and infrastructure conventions of the harness for Python applications, Docker and other stacks (structure, typing, tests, configuration, security, Dockerfile, CI). Use when creating an application, adding a module or a Docker service, or when asked "how to structure" in a harness project.
---

# Application conventions

## Python (default stack)
- **Tooling**: uv (`uv add`, `uv add --dev`, `uv run`), ruff (lint + format, line length 100), mypy strict, pytest + pytest-cov (≥ 80 %).
- **Structure** (`src/` layout):
  ```
  src/<pkg>/
    main.py            # create_app(): wiring only
    config.py          # Settings (pydantic-settings, APP_ prefix)
    api/<domain>.py    # FastAPI routes: validation, HTTP mapping, no business logic
    services/          # business logic, pure and testable
    repositories/      # data access (SQLAlchemy 2), no business rule
    models/ | schemas/ # separate ORM and Pydantic contracts
  tests/               # mirror of src/, conftest.py for fixtures
  ```
- **Code**: annotations everywhere; functions of 50 lines at most; typed business exceptions, turned into HTTP responses by a single handler; `logging` with context, never `print`; immutability by default (`frozen` Pydantic models for value objects).
- **Language**: code, identifiers, comments and logs in English; user-facing text in the language of the application's description.
- **Database**: SQLAlchemy 2 (typed `Mapped[...]` style), Alembic for every schema change (one reversible migration per change), sessions injected through a FastAPI dependency.
- **Configuration**: only through `Settings`; variables documented in the "Configuration" section of the README; no secret in the code, the tests or the CI.

## Docker
- Multi-stage Dockerfile (build with uv, slim runtime), pinned base tag, non-root user, `HEALTHCHECK`, strict `.dockerignore`.
- docker-compose for development: healthchecks, `depends_on` on `service_healthy`, named volumes, optional `env_file`.
- One image = one process. Migrations go through a dedicated command (`docker compose run --rm api alembic upgrade head`).

## Other stacks (without a template)
Same level of rigour; fill in the matching gates in `.harness/config.json`:
| Stack | Lint / format | Types | Tests |
|-------|---------------|-------|-------|
| Node / TypeScript | eslint + prettier | `tsc --noEmit` | vitest or jest |
| .NET | `dotnet format --verify-no-changes` | build `-warnaserror` | xUnit |
| Go | `gofmt -l`, `go vet` | (compilation) | `go test ./...` |

## Security, all stacks
Validation of all input at the boundaries, parameterised queries, object-level authorisation checks, no personal data in the logs, up-to-date dependencies (`uvx pip-audit` / `npm audit`).
