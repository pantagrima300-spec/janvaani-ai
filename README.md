# JanVaani AI

Public-communication and governance-intelligence platform for the Information & Public Relations Department
(IPRD), Uttarakhand. Status, limitations and open decisions are in [PROJECT_STATUS.md](PROJECT_STATUS.md).
Deployment and operations: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## What it does today
- Backend-enforced access control: five roles (Super Administrator, Department Administrator, Government Official, Analyst, Reviewer / Approver), department-based accounts, optional district scoping, administrator-provisioned and administrator-verified accounts, one-time activation/reset links, server-side logout, and audit entries for sign-ins, refusals and account changes. See "Access control" below.
- Draft workflow: draft, review, approval, publish, with revisions, comments and separation of duties.
- Knowledge base with retrieval-grounded generation: citations required, refuses when evidence is weak.
- RSS/Atom ingestion, language detection, lexicon sentiment, topic clustering, rule-based alerts.
- Hash-chained, append-only audit log with a PDF compliance report.
- Executive dashboard built only from the system's own data (empty states when there is none).

- Districts and Issues (people-curated, with a lifecycle and an explainable priority score), plus Super-Administrator-only Settings and Usage pages.

Not built: Celery/Redis, social-media connectors, WebSockets, Garhwali/Kumaoni detection, multi-organisation tenancy (design in [docs/TENANCY_DESIGN.md](docs/TENANCY_DESIGN.md)).

## Access control
Accounts are never self-registered. An administrator provisions an account (no password is set), hands the person a one-time link, the person
chooses a password, and an administrator then records **how they verified the person's identity and government employment**. Until that is recorded
the account cannot sign in. The software cannot verify employment itself; that check is the administrator's responsibility.

| Role | Can do |
|---|---|
| Super Administrator | Everything: all departments and users, audit log, sources, districts, AI/feature settings, usage, knowledge deletion |
| Department Administrator | Create, verify, suspend and reset users of **their own department** (never administrators); rename their department; review drafts; run operations |
| Government Official | Create drafts, handle issues, ingest sources, upload documents, export approved drafts |
| Analyst | Read dashboards and intelligence; create drafts |
| Reviewer / Approver | Review and approve drafts, publish, export; cannot author or administer |

Drafts keep their separation of duties: the approver must differ from the author and the reviewer. The matrix is defined once in
`backend/app/core/permissions.py`; the API sends each user their permission list and the UI only hides what the server would refuse.

**First administrator** (run once, on the server, in the backend environment; the password is typed at a prompt and never stored in a file or shell history):
```powershell
cd backend
.\.venv\Scripts\python -m app.cli create-user --email you@dept.gov.in --name "Your Name" --role super_admin
```
Everyone else is created from **Users** in the app. Lost passwords are reset by an administrator issuing a new one-time link (there is no email service,
so nothing is sent automatically). Only the first Super Administrator can be created from the CLI without a second person; protect shell access to the server accordingly.

## Layout
```
backend/    FastAPI + SQLAlchemy + Alembic  (pytest suite in backend/tests)
frontend/   Next.js 16 / React 19 / Tailwind 4 (proxies /api to the backend)
docs/       Deployment guide
```

## Run locally (development)
Prerequisites: Python 3.12+ (developed on 3.14), Node 20+ (developed on 24). Optional: Ollama with `bge-m3` and `llama3`.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env          # then edit; never commit .env
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m app.cli create-user --email you@example.in --name "Your Name" --role super_admin
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```
```powershell
cd frontend
npm install
npm run dev        # http://localhost:3000 ; BACKEND_URL defaults to http://127.0.0.1:8000
```
The user-creation command prompts for the password (it never appears on the command line). Passwords need 10+
characters and may not be digits-only, repetitive, common, or contain the email name.

## Tests
```powershell
cd backend ; .\.venv\Scripts\python -m pytest -q       # SQLite: 292 pass, 32 skipped (Postgres-only tests)
cd frontend ; npm run typecheck ; npm test ; npm run build
```
Tests run against a temporary SQLite database created by the real Alembic migrations. The Postgres-only tests (audit triggers, restricted role,
concurrency) need a disposable local PostgreSQL: `.\scripts\dev-db.ps1 start`, then `.\scripts\dev-db.ps1 test` (324 pass), then `.\scripts\dev-db.ps1 stop`
(Podman or Docker; throwaway credentials; bound to 127.0.0.1). The suite refuses any database that is not a localhost PostgreSQL named `*_test` because it drops all tables first.
See PROJECT_STATUS.md for the exact commands and results.

## API
With `ENVIRONMENT` other than `production`, interactive docs are at `http://localhost:8000/docs`. In production
they are disabled unless `ENABLE_API_DOCS=true`. Health: `GET /health` (liveness + DB), `GET /ready` (DB migrated to head).

## Security notes
Read the limitations in [PROJECT_STATUS.md](PROJECT_STATUS.md) before any real deployment. In particular: login throttling
is per-process memory, the session token is kept in browser sessionStorage, and the sentiment lexicon and RAG/cluster thresholds
are not validated on real Uttarakhand data.
