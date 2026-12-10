# Universal Business Solutions Platform

A multi-tenant enterprise ERP combined with a reusable digital solutions development and delivery platform. Built with strict architectural separation across **Internal ERP**, **Solution Building Engine**, and **Client Solutions**.

## Architecture Highlights

- **Backend**: Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.x (async), Alembic, Celery, structured JSON logging, PostgreSQL 16 + `pgvector` with Row-Level Security (RLS).
- **Frontend**: React 18, TypeScript (strict), Vite, Tailwind CSS, React Router, TanStack Query, Zustand, React Hook Form, Zod, TanStack Table — organized as an npm workspaces monorepo (`apps/admin-portal` + `packages/*`).
- **Infrastructure**: Docker Compose (PostgreSQL + `pgvector`, Redis, MinIO S3-compatible storage, Nginx reverse proxy, Backend API, Celery Worker, Frontend), GitHub Actions CI.

## Quick Start (Local Development)

### 1. Environment Setup
```bash
cp .env.example .env
```
Review `.env` and update secrets before any non-local deployment.

### 2. Start Core Data Services (Docker)
```bash
docker compose up -d postgres redis minio
```

### 3. Run Backend Locally
```bash
cd backend
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```
- OpenAPI docs: `http://localhost:8000/api/v1/docs`
- Health endpoint: `http://localhost:8000/api/v1/health`

### 4. Run Frontend Locally
```bash
cd frontend
npm install
npm run dev
```
- Admin Portal: `http://localhost:5173`

### 5. Run Full Stack via Docker Compose
```bash
docker compose up --build
```
- Via Nginx reverse proxy: `http://localhost:8080`

## Testing & Quality Checks

```bash
# Backend
cd backend
ruff check .
mypy app
pytest

# Frontend
cd frontend
npm run lint
npm run typecheck
npm run test
npm run build
```

## Engineering Documentation

All architecture, database, security, multi-tenancy, AI, website builder, workflow engine, and roadmap documents live in [`docs/`](docs/):

- [Project Vision](docs/PROJECT_VISION.md)
- [Requirements & Risk Analysis](docs/REQUIREMENTS.md)
- [System Architecture](docs/SYSTEM_ARCHITECTURE.md)
- [Project Structure](docs/PROJECT_STRUCTURE.md)
- [Database Architecture](docs/DATABASE_ARCHITECTURE.md)
- [ER Diagram](docs/ER_DIAGRAM.md)
- [API Standards](docs/API_STANDARDS.md)
- [Security Architecture](docs/SECURITY_ARCHITECTURE.md)
- [Multi-Tenancy](docs/MULTI_TENANCY.md)
- [AI Architecture](docs/AI_ARCHITECTURE.md)
- [Website Builder Architecture](docs/WEBSITE_BUILDER_ARCHITECTURE.md)
- [Workflow Engine Architecture](docs/WORKFLOW_ENGINE_ARCHITECTURE.md)
- [Deployment Architecture](docs/DEPLOYMENT_ARCHITECTURE.md)
- [Testing Strategy](docs/TESTING_STRATEGY.md)
- [Development Roadmap](docs/DEVELOPMENT_ROADMAP.md)
- [Architecture Decisions (ADRs)](docs/ARCHITECTURE_DECISIONS.md)
