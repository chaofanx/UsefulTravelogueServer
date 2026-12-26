# AGENTS.md

FastAPI backend for "好用旅记" (Useful Travelogue) — a multi-user trip expense-tracking & bill-splitting mini-program. Python + SQLAlchemy 2.1 (async) + MySQL, with Alembic migrations.

## Package manager & setup

- **`uv` is the package manager** (there is a `uv.lock`). Use `uv sync` to install; do not use `pip install -r pyproject.toml` or `uv pip install -r pyproject.toml` (the latter ignores `uv.lock`). The Dockerfile also uses `uv sync --locked`.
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
- All v1 API routes are mounted under `/api/v1` and require `Authorization: Bearer <token>` (JWT via `PyJWT`). The admin UI is **SQLAdmin** (`app/admin/`), mounted at `/admin` (excluded from OpenAPI), with form login + signed session from `ADMIN_USERNAME`/`ADMIN_PASSWORD`, not JWT. List/search/sort/edit come from `ModelView`s in `app/admin/views.py`; rules that need cascading cleanup (delete user, delete member, reset cover, VIP toggle) live in `app/services/admin_service.py` / `member_service.py` and are called from view overrides/actions. Admin uses its own session maker (real engine), so tests cover login over HTTP and the rules at service level. After changing `pyproject.toml` deps, run `uv lock`.
- All API responses are normalized to a `{code, message, data}` envelope. Success: `return ok(data)` (`app/schemas/common.py`), and every JSON `/api/v1` route must declare `response_model=ApiResponse[...]` (or a typed envelope like `LoginResponse`; never `response_model=None`, enforced by `tests/test_openapi_contract.py`). Errors: raise `NotFoundError` / `BadRequestError` / `ForbiddenError` (`app/core/exceptions.py`, subclasses of `LookupError` / `ValueError` / `PermissionError`) from services; `app/main.py` maps them to 404 / 400 / 403. Don't write `try/except` + `HTTPException` in endpoints for these.
- **Book-level authorization is mandatory.** Any endpoint with `{book_id}` must depend on `require_book_member` (or `require_book_creator` for dissolving a book / editing aliases) from `app/core/dependencies.py`, not bare `get_current_user`. Exceptions: `POST /books/{id}/join` (user isn't a member yet) and `GET /books/{id}` (invite landing page; non-members get no member list). Services that load a child row by id (bill, schedule) must also filter by `book_id` to prevent cross-book access.
- Bill categories live in `app/utils/constants.py` and are served at `GET /system/categories`; don't duplicate the list in the client.
- DB driver for MySQL is `mysql+asyncmy`. Engine/session/Base live in `app/core/database.py`; config in `app/core/config.py` (pydantic-settings, loads `.env`).

## Migrations (Alembic)

- Generate: `alembic revision --autogenerate -m "描述"` then apply: `alembic upgrade head`. Rollback one: `alembic downgrade -1`.
- `migrations/env.py` imports `app.models` and resolves the URL from `DATABASE_URL` env var → `.env` (`settings.DATABASE_URL`) → `alembic.ini` (last resort, points to localhost), **overriding** the ini default. Don't trust the ini default.
- After changing models, remember tests won't catch missing migrations — run `alembic upgrade head` against MySQL to verify.

## Other gotchas

- WeChat login: when `WECHAT_APP_ID` is empty (dev), the login endpoint fabricates `dev_openid_{code}` instead of calling WeChat. Don't treat that as a bug.
- Settlement endpoints support two algorithms: `smart` (greedy net-balance minimization) and `traditional` (per-bill equal split). Preserve both.
- Excel export uses `openpyxl`; file uploads go to `UPLOAD_DIR` (default `uploads/`).
