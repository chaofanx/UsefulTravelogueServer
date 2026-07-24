# AGENTS.md

FastAPI backend for "好用旅记" (Useful Travelogue) — a multi-user trip expense-tracking & bill-splitting mini-program. Python + SQLAlchemy 2.0 (async) + MySQL, with Alembic migrations.

## Package manager & setup

- **`uv` is the package manager** (there is a `uv.lock`). Use `uv sync` to install; do not use `pip install -r pyproject.toml` (the README's `uv pip install -r pyproject.toml` is not valid uv usage).
- Test/CI dependencies live in the optional `dev` extra. To run tests you must install them: `uv sync --extra dev` (or `--all-extras`).
- Copy env before running anything: `cp .env.example .env`. Set `SECRET_KEY` and `JWT_SECRET_KEY` to real values for any auth flow.
- Runtime is **Python 3.14** (`.python-version`; pycache is `cpython-314`). `pyproject.toml` only requires `>=3.12`, so this is fine, but don't assume 3.12-only behavior.

## Run & verify

- Dev server: `uvicorn app.main:app --reload` (entrypoint `app.main:app`).
- Prod: `gunicorn -k uvicorn.workers.UvicornWorker -w 4 -b 0.0.0.0:8000 app.main:app`.
- Tests: `pytest` (config in `pyproject.toml`: `asyncio_mode = "auto"`, `testpaths = ["tests"]`). With `auto` mode, `@pytest.mark.asyncio` is optional.
- No linter, formatter, or typechecker is configured (no ruff/mypy/black in `pyproject.toml`). Match existing style manually; don't assume a `lint`/`typecheck` command exists.

## Testing quirks (important)

- **Tests run against SQLite, not MySQL.** `tests/conftest.py` uses `sqlite+aiosqlite:///./test.db` and builds the schema via `Base.metadata.create_all` / `drop_all`. They do **not** apply Alembic migrations, so migration bugs won't surface in tests. MySQL does not need to be running to test.
- Tests write to a committed `test.db` file in the repo root.
- The test client overrides `get_db` with a single rolled-back session per test (`conftest.py`).

## Architecture & conventions

- Layered layout under `app/`: `models/` (SQLAlchemy ORM) → `schemas/` (Pydantic) → `services/` (business logic) → `api/v1/endpoints/` (FastAPI routes). New features should follow this; endpoints call services, services take a `db` session.
- All v1 API routes are mounted under `/api/v1` and require `Authorization: Bearer <token>` (JWT via `python-jose`). The admin UI is mounted separately at `/admin` (excluded from OpenAPI) and uses **HTTP Basic** auth from `ADMIN_USERNAME`/`ADMIN_PASSWORD`, not JWT.
- All API responses are normalized to a `{code, message, data}` envelope (see exception handlers in `app/main.py`). Keep new endpoints consistent.
- DB driver for MySQL is `mysql+asyncmy`. Engine/session/Base live in `app/core/database.py`; config in `app/core/config.py` (pydantic-settings, loads `.env`).

## Migrations (Alembic)

- Generate: `alembic revision --autogenerate -m "描述"` then apply: `alembic upgrade head`. Rollback one: `alembic downgrade -1`.
- `migrations/env.py` imports `app.models` and reads `DATABASE_URL` from the environment, **overriding** the hardcoded `sqlalchemy.url` in `alembic.ini`. Always set `DATABASE_URL` (or `.env`) before running migrations; don't trust the ini default.
- After changing models, remember tests won't catch missing migrations — run `alembic upgrade head` against MySQL to verify.

## Other gotchas

- WeChat login: when `WECHAT_APP_ID` is empty (dev), the login endpoint fabricates `dev_openid_{code}` instead of calling WeChat. Don't treat that as a bug.
- Settlement endpoints support two algorithms: `smart` (greedy net-balance minimization) and `traditional` (per-bill equal split). Preserve both.
- Excel export uses `openpyxl`; file uploads go to `UPLOAD_DIR` (default `uploads/`).
