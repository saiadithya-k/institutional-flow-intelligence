# Institutional Flow Intelligence (IFI)

**Institutional Flow Intelligence (IFI)** is a multi-market quantitative trading research platform.  
This repository currently implements **Milestone 1: Project Initialization and Infrastructure** — providing a modular, Python-first FastAPI backend, PostgreSQL with TimescaleDB, Redis, Alembic migrations, Docker Compose orchestration, and automated tests.

> **Note:** Market data ingestion, institutional flow detection, prediction models, reinforcement learning, brokerage integrations, and the frontend dashboard are intentionally deferred to subsequent milestones. Live trading is disabled (`ENABLE_LIVE_TRADING=false`).

---

## Architecture

- **Backend API (`FastAPI`):** Versioned REST API under `/api/v1` with lifespan resource management, Pydantic Settings validation, structured JSON logging, centralized exception handling, and CORS support.
- **Time-Series Database (`PostgreSQL 16 + TimescaleDB`):** Configured via SQLAlchemy 2.x async engine (`asyncpg`), Alembic migrations (`psycopg`), and an initialization script enabling the `timescaledb` extension.
- **In-Memory Store (`Redis 7`):** Async `redis.asyncio` client with AOF persistence for future event distribution, caching, and ranking updates.
- **Containerization (`Docker & Docker Compose`):** Multi-service setup with health checks, persistent volumes, internal bridge networking, and dependency-ordered startup (`backend` waits for healthy `postgres` and `redis`).

---

## Technology Stack

- **Language:** Python 3.12+
- **Web Framework:** FastAPI, Uvicorn
- **Database & ORM:** PostgreSQL 16, TimescaleDB, SQLAlchemy 2.x, Alembic, `asyncpg`, `psycopg`
- **Cache / Messaging:** Redis 7, `redis-py`
- **Configuration & Validation:** Pydantic v2, Pydantic Settings
- **Testing:** Pytest, `pytest-asyncio`, `httpx`
- **Containers:** Docker, Docker Compose

---

## Folder Structure

```text
Institutional Flow Intelligence/
├── backend/
│   ├── alembic/
│   │   ├── versions/
│   │   ├── env.py
│   │   └── script.py.mako
│   ├── app/
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   │   ├── health.py
│   │   │   │   └── system.py
│   │   │   ├── websocket/
│   │   │   └── router.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── exceptions.py
│   │   │   └── logging.py
│   │   ├── database/
│   │   │   ├── base.py
│   │   │   ├── redis.py
│   │   │   └── session.py
│   │   ├── models/
│   │   ├── schemas/
│   │   │   ├── health.py
│   │   │   └── system.py
│   │   ├── services/
│   │   │   └── health_service.py
│   │   ├── utils/
│   │   └── main.py
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_app.py
│   │   ├── test_config.py
│   │   ├── test_health.py
│   │   └── test_services.py
│   ├── alembic.ini
│   ├── pytest.ini
│   └── requirements.txt
├── configs/
├── database/
│   └── init/
│       └── 01_init_timescaledb.sql
├── docker/
│   └── backend.Dockerfile
├── docs/
├── models/
├── research/
│   ├── experiments/
│   └── notebooks/
├── scripts/
├── .env.example
├── .gitignore
├── docker-compose.yml
└── README.md
```

---

## Prerequisites

- **Python:** 3.12 or newer
- **Docker & Docker Compose:** Docker Engine / Docker Desktop with Compose v2+
- **Git**

---

## Environment Setup

1. Copy `.env.example` to `.env` in the repository root:

   **Windows PowerShell:**
   ```powershell
   Copy-Item .env.example .env
   ```

   **Linux / macOS:**
   ```bash
   cp .env.example .env
   ```

2. Edit `.env` and set your local values (never commit `.env` to Git):

   ```env
   APP_ENV=development
   APP_HOST=0.0.0.0
   APP_PORT=8000
   LOG_LEVEL=INFO

   DATABASE_URL=postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5432/ifi_db
   REDIS_URL=redis://localhost:6379/0
   CORS_ORIGINS=http://localhost:3000,http://localhost:5173

   ENABLE_PAPER_TRADING=true
   ENABLE_LIVE_TRADING=false
   ```

> **Note:** When running via Docker Compose, `docker-compose.yml` automatically configures `DATABASE_URL` and `REDIS_URL` to use the internal `postgres` and `redis` hostnames unless overridden via `DOCKER_DATABASE_URL` / `DOCKER_REDIS_URL`.

---

## Docker Setup

1. Validate the Compose configuration:

   ```bash
   docker compose config
   ```

2. Start PostgreSQL (TimescaleDB), Redis, and the FastAPI backend:

   ```bash
   docker compose up --build -d
   ```

3. Check container status and health:

   ```bash
   docker compose ps
   docker compose logs -f backend
   ```

4. Stop services (preserving persistent volumes):

   ```bash
   docker compose down
   ```

---

## Database Setup & Migrations

When PostgreSQL starts for the first time via Docker Compose, `database/init/01_init_timescaledb.sql` automatically enables the `timescaledb` extension.

To run Alembic migration commands from `backend/`:

**Windows PowerShell:**
```powershell
cd backend
alembic current
alembic upgrade head
```

**Linux / macOS:**
```bash
cd backend
alembic current
alembic upgrade head
```

---

## Local Backend Startup (Without Dockerizing Backend)

You can run PostgreSQL and Redis in Docker while running FastAPI locally in a Python virtual environment:

**Windows PowerShell:**
```powershell
docker compose up -d postgres redis
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

**Linux / macOS:**
```bash
docker compose up -d postgres redis
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

---

## API Documentation & Endpoints

When `APP_ENV` is not `production`, interactive API docs are available at:

- **Swagger UI:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`
- **OpenAPI JSON:** `http://localhost:8000/api/v1/openapi.json`

### Milestone 1 Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Combined health check distinguishing application status from dependency health (`200` healthy, `503` degraded) |
| `GET` | `/api/v1/health/database` | PostgreSQL connectivity and TimescaleDB extension check |
| `GET` | `/api/v1/health/redis` | Redis `PING` connectivity check |
| `GET` | `/api/v1/system/info` | Non-sensitive platform metadata and trading mode flags |

---

## Testing

Run the automated test suite from `backend/`:

**Windows PowerShell:**
```powershell
cd backend
pytest -v
```

**Linux / macOS:**
```bash
cd backend
pytest -v
```

---

## Troubleshooting

- **Docker daemon not running:** Start Docker Desktop (Windows/macOS) or the Docker daemon (`sudo systemctl start docker` on Linux) before running `docker compose up`.
- **`DATABASE_URL` or `REDIS_URL` validation error on startup:** Ensure `.env` exists and both URLs are non-empty (`postgresql+asyncpg://...` and `redis://...`).
- **`ENABLE_LIVE_TRADING` error:** Keep `ENABLE_LIVE_TRADING=false`; live trading is intentionally blocked in Milestone 1.
- **Port 5432, 6379, or 8000 already in use:** Override `POSTGRES_PORT`, `REDIS_PORT`, or `APP_PORT` in `.env`.

