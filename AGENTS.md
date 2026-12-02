# Repository Guidelines

## Project Structure & Module Organization

This is a Python 3.11 FastAPI service. Application code is under `app/`: routers and endpoint handlers are in `app/api/`, business logic in `app/service/`, persistence in `app/repository/`, SQLAlchemy models in `app/models/`, and Pydantic schemas in `app/schemas/`. Shared configuration and database dependencies live in `app/core/`; `app/main.py` assembles the application. Keep database revisions in `alembic/versions/`. Docker build files are in `docker/`. Follow the existing flow from router to endpoint, service, and repository.

## Build, Test, and Development Commands

- `poetry install` installs project and development dependencies.
- `cp .env.example .env` creates local configuration; fill in required values before starting the service.
- `docker-compose up -d` starts the API and local Postgres containers.
- `make migration_init` applies Alembic migrations to the database.
- `poetry run alembic revision --autogenerate -m "<message>"` creates a migration; review generated SQL before applying it.
- `poetry run uvicorn app.main:app --reload` runs the API locally when dependencies and configuration are ready.
- `poetry run pytest .` runs the documented pytest suite. There is currently no `tests/` directory; add tests under `tests/` with `test_*.py` filenames.

## Coding Style & Naming Conventions

Use four-space indentation and the existing async style for request and database code. Use `snake_case` for modules, functions, and variables, and `PascalCase` for classes. Black is a development dependency; format Python changes with `poetry run black <paths>`. Keep endpoint handlers focused on HTTP concerns and put domain behavior in services.

## Testing Guidelines

Write pytest tests for changed behavior, especially API validation, authorization, and repository queries. Name test files `test_<area>.py` and test functions `test_<behavior>`. Run the focused file or test first, then `poetry run pytest .`; no coverage threshold is configured.

## Commit & Pull Request Guidelines

Recent commits use short prefixes such as `feat:`, `fix:`, and `chore:` followed by a concise summary; Korean or English summaries are both used. PRs should explain the change, note API or schema changes and migration/configuration impact, and include verification steps. The GitHub workflow deploys pushes to `main` to Fly.io, so describe release impact clearly.

## Security & Configuration

Keep credentials in `.env`; never commit populated secrets. Start from `.env.example`. Some report and image workflows require separately supplied prompt files under `app/prompt/`; follow the README setup instructions and do not add private prompt/configuration files to commits.
