# Deployment guide: single VM, Docker Compose

**Honesty note (read first).** Real Docker Engine was never available on the development machine, and **nothing has been deployed to a VM or
to production**. A one-off *local staging rehearsal* was run on the developer's Windows PC with **Podman 6.0.2 driven through the Docker Compose
v5.8.1 client** (Podman's Docker-compatible API), with throwaway secrets and a throwaway self-signed certificate, bound to 127.0.0.1, then destroyed. It built
all three images, started the whole stack and exercised it (see "Local staging rehearsal" below). It is **not** a Docker Engine test, not a Linux host,
not a real certificate/DNS, and does not show real client-IP behaviour. Treat the first real deployment as a second rehearsal on a staging VM.
Nothing here deploys anything by itself.

| Item | Status |
|---|---|
| Migrations 0001–0010 on PostgreSQL 16 (empty and populated, up and down; 0010 also checked with old-role rows) | **run** |
| Restricted role `janvaani_app` (`deploy/db/roles.sql`), attacks on `audit_logs` | **run** |
| Full test suite as the restricted role | **run** (324 pass) |
| `pg_dump -Fc` / `pg_restore` commands, restore to a fresh cluster | **run** (in a container, by hand) |
| `docker compose config`, image builds, container start, network isolation | **run locally under Podman + Compose v5.8.1 client** (not Docker Engine) |
| Audit signatures (HMAC, migration 0009), anchors, tamper tests incl. tail deletion with and without an anchor | **run** (part of the 324) |
| Access control: role/permission matrix for every role on 15 endpoints, account provisioning, activation, verification, reset, logout, session invalidation | **run** (`tests/test_accounts.py`, SQLite and PostgreSQL) |
| `scripts/restore-rehearsal.ps1` end to end on a real dump (5 cases) | **run** via Podman |
| `scripts/backup.sh`, `scripts/apply-roles.sh` | **run only against a Podman-backed `docker` shim** (not Docker Compose); `.ps1` twins and `restore-rehearsal.sh` are only syntax-checked |
| `scripts/check_deploy.py` (static checks of compose, nginx, Dockerfiles, env example) | run; **static only**, not a substitute for `docker compose config` / `nginx -t` |
| nginx syntax/behaviour, TLS, HTTP→HTTPS | **run** with `nginx:1.27-alpine` and a self-signed cert on 127.0.0.1; no real CA certificate |
| `scripts/backup.ps1` (unmodified) and `restore-rehearsal.ps1` on a dump of the staging DB | **run**, entries=8 keyed=8 legacy=0, anchor ok (through a `docker` shim to Compose; Windows file modes unchecked) |
| `scripts/preflight.py`, `next build` (standalone output) | run |

## 1. Topology
```
Internet ──443/80──> proxy (nginx) ──/api──> backend (uvicorn) ──> db (PostgreSQL 16)
                         └──────────────/──> frontend (Next.js)
```
- Only `proxy` publishes ports. `db` is on an `internal` network. `backend`/`frontend` publish nothing. `backend` also has an outbound-only network (feeds, Ollama).
- nginx has a fixed address (`172.28.0.10`); `FORWARDED_ALLOW_IPS` trusts only that, so throttling and the audit log see real client IPs.
- Containers run non-root, `cap_drop: ALL`, `no-new-privileges`, read-only root filesystems (backend, frontend, migrate).
- **Two database identities.** `janvaani_owner` owns the tables and is used only by the `migrate` one-shot and by backups. `janvaani_app` is a restricted role that the running
  backend uses: ordinary read/write on data tables, **SELECT and INSERT only on `audit_logs`**, read-only on `alembic_version`, no DDL, no TRUNCATE, cannot disable or drop triggers,
  cannot change privileges or set `session_replication_role`. The backend container never holds the owner password.
- Feed ingestion scheduling is **not** included: run `docker compose exec backend python -m app.cli ingest` from the VM's cron.

## 2. Prerequisites you must supply
- A VM with Docker Engine + Compose v2 (you purchase and secure it), a DNS name, and a TLS certificate (`deploy/certs/fullchain.pem`, `privkey.pem`; git-ignored).
- Edit `server_name` in `deploy/nginx.conf` (placeholder `janvaani.example.invalid`).
- Host firewall: 80/443 (and SSH from known addresses) only. Docker publishes ports around host firewalls such as ufw; verify with an external scan that 5432 and 8000 are closed.

## 3. Configuration
```
cp .env.production.example .env.production      # on the VM; chmod 600; never commit
export COMPOSE_ENV_FILES=.env.production         # so every `docker compose` call below sees the required variables
python scripts/preflight.py --env-file .env.production     # must exit 0
docker compose config                                       # validates the compose file
```
Fill in `PUBLIC_ORIGIN`, `SECRET_KEY`, `AUDIT_HMAC_KEY` (a third, different secret), `POSTGRES_PASSWORD` (owner) and a **different** `APP_DB_PASSWORD` (generate on the VM, URL-safe characters only).
**Set `AUDIT_HMAC_KEY` before the first start** and keep a sealed offline copy: it signs every audit entry, only the backend holds it (never a database role), and losing it makes signed entries unverifiable. On rotation move the old value to `AUDIT_HMAC_KEYS_PREVIOUS` (comma separated); do not discard it.
Run `backend\.venv\Scripts\python scripts\check_deploy.py` too: it statically checks that only the proxy publishes ports, the backend never gets the owner credential or `migrate` the audit key, nginx upstreams match services, and so on.
Preflight fails on missing/short/placeholder secrets, an audit key equal to `SECRET_KEY`, identical owner and app passwords, a `DATABASE_URL` that uses an owner role, SQLite, non-HTTPS or wildcard origin, public API docs,
a disabled SSRF guard and `FORWARDED_ALLOW_IPS=*`. It checks text only; it does not prove the stack works.

## 4. First start (order matters)
```
docker compose build
docker compose up -d db
docker compose --profile tools run --rm migrate                  # alembic upgrade head, as the owner role
sh scripts/apply-roles.sh        # or .\scripts\apply-roles.ps1   -> creates/refreshes janvaani_app (needs APP_DB_PASSWORD)
docker compose run --rm backend python -m app.cli create-user --email ... --name ... --role super_admin   # first administrator; prompts for the password
docker compose up -d
```
Migrations are a deliberate manual step. Re-run `apply-roles` after any migration that adds tables (default privileges also cover new tables). Take a backup before every later migration.
Checks: `docker compose ps` all healthy; the site loads over HTTPS; `/health` and `/ready` return 404 publicly; ports 5432 and 8000 are closed from outside the VM.
After migration 0006 on an existing database: `docker compose run --rm backend python -m app.cli reclassify-locations`; review the seeded department names.

### Accounts, roles and first administrator
- **Upgrading from an older release (migration 0010):** roles are renamed `director_iprd` → `super_admin`, `section_officer` → `department_admin`, `pr_analyst` → `analyst`; two roles (`official`, `reviewer`) are new. **Existing accounts are marked verified as of their creation date so nobody is locked out. That records that they existed, not that anyone re-checked them: re-verify real accounts, and give each non-super-admin a department** (Users page), because administrators scope by department. Existing accounts have no department until you set one.
- **First administrator:** the only account created without a second person. Run `python -m app.cli create-user --role super_admin ...` on the server (section 4); the password is typed at a prompt. Treat shell access to the server as the trust anchor for this one account.
- **Everyone else:** Users page → provision (no password) → give the person the one-time link (shown once, 72 h; in person or another trusted channel) → they set a password → an administrator records how identity and employment were verified → the account can sign in. Nothing is emailed; there is no SMTP integration.
- **Lost password:** an administrator issues a new one-time link (2 h). Only a Super Administrator can do this for administrators.
- **Sessions:** sign-out, password change/reset, suspension, role or department change end every session of that user (`token_version`). Tokens expire after `ACCESS_TOKEN_MINUTES` (default 60).
- **Audit trail:** `auth.login`, `auth.login_failed` (with reason), `auth.logout`, `auth.access_denied`, `auth.password_change`, `auth.password_set`, `auth.reset_issued`, `user.create`, `user.verify`, `user.update`, `department.*`. One-time tokens are never written to the log.

## 5. Backend environment reference
See `backend/.env.example`. `ENVIRONMENT=production` enforces `SECRET_KEY`, disables API docs and sends HSTS. `DATABASE_URL` accepts `postgres://` and `postgresql://` and rewrites them to
`postgresql+psycopg://` (psycopg 3 is the only supported driver; psycopg2 is neither installed nor used). `MIGRATION_DATABASE_URL` (owner role) is read by Alembic only.
`LLM_PROVIDER=gemini` sends prompt text to Google: do not enable without an explicit data-handling decision; the key comes only from the environment.

## 6. Updates and rollback
1. Back up (section 7). 2. `docker compose build`. 3. `docker compose --profile tools run --rm migrate`. 4. `sh scripts/apply-roles.sh`. 5. `docker compose up -d`.
Code rollback is re-deploying the previous image. Schema rollback (`alembic downgrade`) was exercised on PostgreSQL 16 with data, and a rollback to 0005 and forward again preserved every row and the
audit chain. **Downgrades are lossy by design**: 0006 drops the `posts` mention columns and the issue tables, 0004 drops posts/sources/topics, and **0001 drops the audit log entirely**. Never downgrade
below 0001 on a database whose audit history matters; prefer restoring a backup. Always rehearse on a restored copy first.

## 7. Backups
`sh scripts/backup.sh` / `.\scripts\backup.ps1` run `pg_dump -Fc` as the owner role inside the container into `./backups/` (git-ignored). **The scripts themselves have not been run**; the `pg_dump` command they wrap has.
The dump holds personal and audit data: encrypt it, keep copies off the VM, restrict access, set a retention period, schedule it and alert on failure. A backup never restored is unproven.
Known gaps: no encryption, rotation, off-site copy, or failure alerting is provided; dumps do not include roles (see the restore step below); point-in-time recovery is not set up.

## 8. Restore runbook (rehearse on a scratch machine before you need it)
The restore was tested by hand with the same commands against a disposable PostgreSQL 16, including onto a **fresh cluster that had no `janvaani_app` role**.
1. Stop writers: `docker compose stop backend frontend proxy`. Keep the damaged volume until the restore is verified.
2. Start an **empty** database (new volume or scratch stack). Never restore into a non-empty database (tested: it fails on existing objects).
3. Restore without ACLs, because a dump's GRANTs name `janvaani_app` and fail on a cluster where that role does not exist yet:
   `docker compose exec -T db pg_restore -U janvaani_owner -d janvaani --no-owner --no-acl --exit-on-error < backups/<file>.dump`
4. Re-create the restricted role and grants: `sh scripts/apply-roles.sh`.
5. `docker compose run --rm backend alembic current` must show the expected head (run as the app role this was verified to work: it only reads `alembic_version`).
6. Start the backend; as a Super Administrator open **Audit → Verify hash chain**. It must report the chain intact. A break means the dump or the restore is wrong: investigate, do not "fix" rows.
7. Start frontend and proxy. Record the incident and the restore time.

**Automated rehearsal (recommended before any real restore, and routinely):** `$env:AUDIT_HMAC_KEY="<audit key>"; .\scripts\restore-rehearsal.ps1 -Dump .\backups\<file>.dump [-Anchor "<id>:<hash>"]` (Linux: `sh scripts/restore-rehearsal.sh <dump> [anchor]`, not yet run). It restores into a throwaway local container, re-applies the restricted role, checks the schema head and verifies every hash, signature and the anchor, then destroys the container. It needs Podman or Docker on the machine running it and the backend virtualenv.
Tested result on a populated database (1,443 audit rows, 111 posts, 19 users): identical row counts, both audit triggers enabled, schema at head, chain verified, restricted privileges re-applied.

## 9. Database security verification (what was proven, and what was not)
Run on a disposable PostgreSQL 16, localhost only, with the whole suite executed **as `janvaani_app`** (migrations as the owner):
- As the restricted role, 22 statements are denied: UPDATE, DELETE, TRUNCATE (also CASCADE) on `audit_logs`; DISABLE TRIGGER (named and ALL); DROP TRIGGER; DROP FUNCTION; DROP/ALTER/RENAME TABLE; creating triggers, tables or functions;
  changing the owner; `SET session_replication_role = replica`; `ALTER ROLE ... SUPERUSER`; and writing to `alembic_version`. A self-`GRANT` does not error in PostgreSQL but is verified to grant nothing.
- Defence in depth: the owner role is still stopped by the triggers (UPDATE/DELETE/TRUNCATE). The chain detects a changed row, a deleted or reordered middle row, a forged entry with a wrong hash, **a correctly hashed forged entry that lacks a valid keyed signature** (migration 0009; key only in the backend), and, **when you supply an anchor recorded earlier outside the database, removal of the newest entries**.
- Verified on a real dump through `scripts/restore-rehearsal.ps1`: right key passes; wrong key fails at entry 1; a dump with the newest entry deleted **passes without an anchor** and **fails with one**.
- Concurrency: 120/120 concurrent audit writes succeed with the advisory lock; without it 92/120 fail on the `prev_hash` unique index (no corruption).
**Not prevented / not detected (known limits):**
1. The **owner/superuser role can disable the triggers** and rewrite history. The chain then detects edits, middle deletions and unsigned forgeries (they cannot produce valid signatures), but:
2. **Deleting the newest entries is detected only against an anchor you recorded earlier.** Entries newer than your last recorded anchor can be removed without trace. Anchoring is a manual or cron procedure (below); it is only as good as where you keep the anchors.
3. **Anyone who obtains `AUDIT_HMAC_KEY` can forge valid entries.** The key lives in the backend's environment (and your sealed offline copy), so a compromise of the running backend or of the VM exposes it. The signature protects against database-level forgery, not against a compromised application.
4. **Entries written before the key existed (the "legacy segment") are hash-chained but not signed**, and cannot be signed retroactively (that needs UPDATEs the triggers forbid). Rolling back migration 0009 discards all signatures; after re-upgrading, those entries count as legacy. Treat a 0009 downgrade as an integrity event.
5. **Key loss** makes signed entries unverifiable (they will report as failing), and **key rotation** requires moving the old key to `AUDIT_HMAC_KEYS_PREVIOUS`. Verification accepts any listed key, so a leaked previous key remains able to forge until the history is re-anchored.
6. The database superuser inside the container (`janvaani_owner` is the bootstrap superuser of the bundled Postgres) is outside this model; protect that credential and keep it out of the backend.

To repeat the tests: `.\scripts\dev-db.ps1 start`, `.\scripts\dev-db.ps1 test`, `.\scripts\dev-db.ps1 stop` (Podman or Docker; throwaway credentials; 127.0.0.1 only), or run the manual commands in `PROJECT_STATUS.md`.

### Anchoring the audit log (operating procedure)
An anchor is `<entry id>:<entry hash>` of the newest audit entry. It is not secret, but it must be stored **where a database administrator cannot change it**: a signed register kept by a records officer, an email to an external mailbox, a printed page, or another organisation's system.
- Produce one: Super Administrator → Audit → **Show current anchor**, or `docker compose exec backend python -m app.cli audit-anchor` (prints the anchor on the first line).
- Verify against one: Audit → paste it under "Previously recorded anchor" → **Verify hash chain**, or `python -m app.cli audit-verify --anchor <id>:<hash>` (exit 0 only if the chain, every signature and the anchor are all good).
- Suggested cadence (a decision for you, not enforced): a fresh anchor after every month-end close and before every restore or upgrade; verify the previous anchor each time. The PDF compliance report also prints the current anchor.
- An old anchor stays valid as the log grows; a verification that fails with "the anchored entry no longer exists" means newest entries were removed.

## 10. Supabase (or any managed PostgreSQL) as an external option
Supported by configuration only; **nothing in this repository connects to, migrates or modifies any Supabase project, and no test or script will.**
- Use `DATABASE_URL=postgresql://...?sslmode=require` (rewritten to psycopg 3). Run migrations with an owner-equivalent role via `MIGRATION_DATABASE_URL` against a **new, empty database or staging project**, never against a database that already holds data you cannot lose.
- `deploy/db/roles.sql` was verified on stock PostgreSQL 16 only. On a managed service, check the provider's role model (the `postgres` role is not a true superuser; pooled connections; existing roles) before applying it, and do not run it on a shared database unreviewed.
- Poolers: advisory locks used by the audit chain are transaction-scoped (`pg_advisory_xact_lock`), which is compatible in principle with transaction-mode pooling, but **this is untested**. psycopg 3 prepared statements may need `prepare_threshold=None` behind PgBouncer-style poolers. Use the direct connection for migrations.
- Backups: use the provider's backups and restore procedure; the scripts here target the bundled container only.
- The test suite refuses any `TEST_DATABASE_URL` that is not a localhost PostgreSQL whose name ends in `_test` (it drops every table first).

## Local staging rehearsal (2026-12-03, destroyed afterwards)
Setup: Podman 6.0.2 (WSL machine) + `docker-compose.exe` v5.8.1 (SHA-256 checked) against Podman's Docker-compatible socket; random throwaway secrets, 2-day self-signed
cert, published only on 127.0.0.1 (8443 and 18080, because host port 8080 was already used by another program); one throwaway user. Verified:
- Compose file valid; `backend`, `frontend`, `migrate` images build; base tags `python:3.14-slim`, `node:24-slim`, `nginx:1.27-alpine` exist; `nginx -t` passes inside the stack.
- `migrate` brought the schema to 0009; `apply-roles.ps1` applied the restricted role; the backend, connected as `janvaani_app`, was denied UPDATE/DELETE/TRUNCATE/DDL on `audit_logs`.
- HTTPS works; HTTP redirects with 301; security headers present; `/health` and `/ready` return 404 publicly; login throttle and the 12 MB body limit (413) behave as configured.
- Isolation: the db is unreachable from the host, frontend and proxy; only the proxy publishes ports.
- `backup.ps1` produced a dump; `restore-rehearsal.ps1` restored it, confirmed head 0009, and verified 8 signed entries against an anchor.

**Not verified / caveats.** Not real Docker Engine, not a Linux VM, no real DNS or CA certificate. Podman's host NAT presents every client as the gateway address (10.89.1.2), so
**real client-IP logging and the XFF/`FORWARDED_ALLOW_IPS` chain are untested**. The HTTP redirect dropped the port only because of the staging port mapping. `backup.ps1` ran through a shim;
file modes unchecked. The nginx master process runs as root with all but four capabilities dropped (stock image behaviour). The `useradd` uid warning in the image build is harmless. Staging used
hashing embeddings and `LLM_PROVIDER=none` (no Ollama/Gemini). The Audit page UI was not viewed in a browser. `scripts/preflight.py` was deliberately not run against a localhost origin.

## 11. Launch checklist
- [ ] `AUDIT_HMAC_KEY` generated, different from every other secret, stored sealed offline; an anchoring cadence and a storage place outside the database are decided and a first anchor is recorded.
- [ ] `check_deploy.py` passes; one restore rehearsal passed on a real backup (including a deliberate wrong-key and anchor check).
- [ ] Preflight exits 0 with the real `.env.production`; `docker compose config` is clean; owner and app passwords differ.
- [ ] Staging rehearsal done end to end: build, migrate, apply roles, create user, back up, restore to a scratch machine, verify the chain.
- [ ] The running backend connects as `janvaani_app` (check: `docker compose exec db psql -U janvaani_owner -d janvaani -c "select usename, count(*) from pg_stat_activity where datname='janvaani' group by 1"` shows `janvaani_app`, not the owner); the owner password exists only in `.env.production` and the migrate/backup path.
- [ ] TLS certificate valid; HTTP redirects to HTTPS; `nginx -t` passes; HSTS only once HTTPS is permanent.
- [ ] External scan: only 80/443 open.
- [ ] Backups scheduled, encrypted, copied off the VM; one restore rehearsed. Head-hash anchoring decision recorded (limit 2 and 3 above).
- [ ] Known limits accepted: per-process login throttling, no MFA, token in sessionStorage with no revocation, CSP allows inline scripts, unvalidated sentiment/priority/gazetteer thresholds (`PROJECT_STATUS.md`).
- [ ] Data-handling decision recorded for any external LLM. Hindi lexicon and department names reviewed by a native speaker / the department.
- [ ] An owner named for patching base images and dependencies (`npm audit`, Python pins).

## Vercel (experimental, untested)

`backend/index.py` re-exports the FastAPI app for Vercel's Python runtime. Create two Vercel projects from this repo:
`frontend` (Root Directory `frontend`, preset Next.js, env `BACKEND_URL` = the backend project's origin) and `backend`
(Root Directory `backend`, env vars as in `.env.production.example` plus `DATABASE_URL` and `CORS_ORIGINS`).
Run `alembic upgrade head` and `python -m app.cli create-user --role super_admin ...` from your own machine against a new,
empty database. **Not verified on Vercel:** build/runtime behaviour, Python version, function time limits versus LLM calls,
per-instance (in-memory) login throttling, and upload/ingestion on a read-only filesystem. The reference deployment remains
Docker Compose + nginx + PostgreSQL.
