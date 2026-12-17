# Useful Travelogue — Backend Server

English | [简体中文](README.zh.md)

![Useful Travelogue Banner](./docs/images/hero.jpg)

Backend API service for Useful Travelogue (好用旅记), a WeChat Mini Program for group travel expense tracking and bill splitting.

## Related Repositories

- **Mini Program (frontend):** https://github.com/chaofanx/UsefulTravelogue
- **Backend API server:** https://github.com/chaofanx/UsefulTravelogueServer

## Tech Stack

- **Python** 3.12+ (developed on 3.14)
- **FastAPI** 0.136.3 — async web framework
- **SQLAlchemy** 2.0.50 — async ORM (`asyncmy` driver for MySQL)
- **MySQL** 9.0 — database
- **Alembic** 1.18.4 — database migrations
- **JWT** (`python-jose`) — authentication and authorization
- **SQLAdmin** — admin panel mounted at `/admin`
- **openpyxl** — Excel export

## Quick Start

```mermaid
flowchart TB
  MP["WeChat Mini Program (UsefulTravelogue)<br/>Skyline + TDesign · utils/env.js · AppID"]

  subgraph Stack["Docker Compose Stack (UsefulTravelogueServer)"]
    App["app container (:8000)<br/>FastAPI + Uvicorn · Alembic Migrations"]
    MySQL[("mysql container<br/>MySQL 9.0")]
    Vol["Docker Volumes<br/>MySQL Data + Uploaded Files"]
  end

  WX["WeChat Open Platform<br/>WECHAT_APP_ID / SECRET<br/>(Dev OpenID fallback locally)"]

  MP -->|"HTTPS · /api/v1 (Bearer JWT)"| App
  App -->|"SQLAlchemy AsyncIO"| MySQL
  App -->|"Code Verification"| WX
  MySQL --- Vol
  App --- Vol
```

### 1. Clone the repository

```bash
git clone https://github.com/chaofanx/UsefulTravelogueServer.git
cd UsefulTravelogueServer
```

### 2. Install dependencies

The project uses [uv](https://docs.astral.sh/uv/):

```bash
uv sync
# Include test dependencies:
uv sync --extra dev
```

### 3. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` and fill in the database URL, WeChat AppID/Secret, `SECRET_KEY`, `JWT_SECRET_KEY`, and admin credentials.

### 4. Start MySQL (Docker)

```bash
docker compose up -d mysql
```

### 5. Run database migrations

```bash
uv run alembic upgrade head
```

### 6. Start the development server

```bash
uv run uvicorn app.main:app --reload
```

API documentation:

- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- Admin panel: http://localhost:8000/admin

### 7. Production deployment

```bash
gunicorn -k uvicorn.workers.UvicornWorker -w 4 -b 0.0.0.0:8000 app.main:app
```

Or deploy everything with Docker Compose:

```bash
docker compose up -d
```

## Project Structure

```mermaid
flowchart TB
  subgraph Client["Clients"]
    MP["WeChat Mini Program<br/>Bearer JWT · /api/v1"]
    Doc["Swagger / ReDoc · SQLAdmin (/admin)"]
  end

  subgraph App["FastAPI Async Layered Architecture"]
    API["API Routes & Validation<br/>app/api/v1/endpoints · schemas (Pydantic)"]
    Svc["Business Logic & Core<br/>app/services · core (JWT / Config / Auth)"]
    ORM["Data Access Layer (models)<br/>SQLAlchemy AsyncIO + asyncmy"]
  end

  subgraph Data["Persistence & Export"]
    DB[("MySQL 9.0<br/>Alembic Migrations")]
    File["Excel Export (openpyxl)<br/>StaticFiles (/uploads)"]
  end

  Client --> API
  API --> Svc
  Svc --> ORM
  Svc --> File
  ORM -->|"Auto commit / rollback"| DB
```

```
├── app/
│   ├── main.py                 # FastAPI application entry
│   ├── core/                   # Core modules
│   │   ├── config.py           # Settings (pydantic-settings)
│   │   ├── database.py         # Database engine and Base
│   │   ├── security.py         # JWT and password hashing
│   │   ├── dependencies.py     # Shared dependencies (get_current_user, book-level auth)
│   │   └── exceptions.py       # Business exceptions
│   ├── models/                 # SQLAlchemy ORM models
│   │   ├── user.py
│   │   ├── book.py
│   │   ├── bill.py
│   │   ├── schedule.py
│   │   ├── member.py
│   │   ├── feedback.py
│   │   ├── settlement_record.py
│   │   └── system_config.py
│   ├── schemas/                # Pydantic request/response models
│   ├── api/v1/                 # API v1 routes
│   │   └── endpoints/          # Endpoint implementations
│   ├── services/               # Business logic layer
│   ├── admin/                  # SQLAdmin admin panel
│   └── utils/                  # Utilities and constants
├── migrations/                 # Alembic migrations
├── tests/                      # pytest test suite
├── docker-compose.yml          # Docker Compose services
├── Dockerfile                  # Multi-stage build
├── alembic.ini                 # Alembic configuration
└── pyproject.toml              # Project dependencies
```

## API Overview

All endpoints are prefixed with `/api/v1`. Responses use a `{code, message, data}` envelope. Except for login, endpoints require `Authorization: Bearer <token>`.

| Module | Endpoint | Description |
|--------|----------|-------------|
| User | `POST /user/login` | WeChat login |
| User | `GET /user/profile` | Get user profile |
| User | `PUT /user/profile` | Update user profile |
| Books | `GET /books` | List books |
| Books | `POST /books` | Create a book |
| Books | `GET /books/{id}` | Get book details |
| Books | `PUT /books/{id}` | Update a book |
| Books | `PUT /books/{id}/aliases` | Update member aliases |
| Books | `DELETE /books/{id}` | Dissolve a book |
| Bills | `GET /books/{id}/bills` | List bills |
| Bills | `POST /books/{id}/bills` | Create a bill |
| Bills | `PUT /books/{id}/bills/{bill_id}` | Update a bill |
| Bills | `DELETE /books/{id}/bills/{bill_id}` | Delete a bill |
| Schedules | `GET /books/{id}/schedules` | List schedules |
| Schedules | `POST /books/{id}/schedules` | Create a schedule |
| Schedules | `PUT /books/{id}/schedules/{schedule_id}` | Update a schedule |
| Schedules | `DELETE /books/{id}/schedules/{schedule_id}` | Delete a schedule |
| Members | `POST /books/{id}/members` | Add a member |
| Members | `POST /books/{id}/join` | Join a book (invite flow) |
| Members | `DELETE /books/{id}/members/{member_id}` | Remove a member |
| Statistics | `GET /books/{id}/statistics` | Expense statistics |
| Settlements | `GET /books/{id}/settlements` | Settlement plan |
| Settlements | `GET /books/{id}/settlements/team` | Team settlement plan |
| Settlements | `GET /books/{id}/settlements/records` | List settlement records |
| Settlements | `POST /books/{id}/settlements/records` | Create a settlement record |
| Settlements | `DELETE /books/{id}/settlements/records/{record_id}` | Delete a settlement record |
| Export | `GET /books/{id}/export` | Export to Excel |
| Feedback | `POST /feedback` | Submit feedback |
| System | `GET /system/about` | About info |
| System | `GET /system/emojis` | Emoji options for the "Other" category |
| System | `GET /system/categories` | Bill categories |
| System | `GET /system/exchange-rates` | Currencies and CNY exchange rates |
| Upload | `POST /upload` | Upload an image (avatar/cover), returns a relative `/uploads/...` path served by StaticFiles |

## Development Notes

### Testing

```bash
pytest
```

Tests run against SQLite (`test.db`) rather than MySQL and build the schema with `Base.metadata.create_all`, so Alembic migrations are not exercised by tests.

### WeChat Login

In development, when `WECHAT_APP_ID` is not configured, `dev_openid_{code}` is used as the openid for local testing. For production, set `WECHAT_APP_ID` and `WECHAT_APP_SECRET` in `.env`.

### Database Migrations

```bash
# Generate a new migration (after model changes)
alembic revision --autogenerate -m "description"

# Apply migrations
alembic upgrade head

# Roll back one revision
alembic downgrade -1
```

### Settlement Algorithms

```mermaid
flowchart TB
  subgraph Trad["traditional mode (4 transfers)"]
    T_B["Bob"] -->|"Meal 100"| T_A["Alice"]
    T_C["Carol"] -->|"Meal 100"| T_A
    T_A -->|"Ticket 50"| T_B
    T_C -->|"Ticket 50"| T_B
  end

  subgraph Smart["smart mode (1 minimal transfer)"]
    S_C["Carol<br/>Net -150"] -->|"Optimal Match 150"| S_A["Alice<br/>Net +150"]
    S_B["Bob<br/>Net 0 (Settled)"]
  end
```

- **smart mode**: computes each member's net balance and greedily matches transfers to minimize the number of transactions
- **traditional mode**: splits each bill equally among participants and lists transfers per person
