# JanVaani AI: project status

Last updated: 2026-12-04. Phase history is in [PROGRESS.md](PROGRESS.md). Run/deploy instructions: [README.md](README.md), [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

**Verification (this machine, 2026-12-04, final):** backend pytest 292 pass + 32 skipped (Postgres-only) on SQLite; **324 pass on PostgreSQL 16** (owner + restricted role);
frontend typecheck clean, 8 vitest tests pass, `next build` succeeds (17 routes); `scripts/check_deploy.py` 38/38 static checks;
`npm audit --omit=dev` 0 vulnerabilities; `pip-audit -r backend/requirements.txt` no known vulnerabilities. Users, login, reset and profile pages exercised in a browser against a
throwaway database (desktop, 768 px, 375 px without horizontal scroll). **Not run:** real Docker Engine, a VM, real HTTPS/DNS, any real feed, any real data. Last Docker-Compose-under-Podman rehearsal is below and predates the access-control work.

## Tranche 1 (approved 2026-12-03): done
**Security / P0**
- Failed-login throttling: 5 per (IP, email) and 30 per IP per 15 min, HTTP 429 + `Retry-After`; checked before the password. In-memory, per process.
- API security headers (nosniff, frame deny, no-referrer, CSP `default-src 'none'`, HSTS in production, `no-store` on `/api`); Next.js headers incl. CSP and HSTS (production build).
- `/docs`, `/redoc`, `/openapi.json` disabled in production unless `ENABLE_API_DOCS=true`.
- Password policy (length 10+, not digits-only, not repetitive, not in a short common list, not containing the email name), applied by API and CLI.
- Audit chain: Postgres advisory lock (untested without a server) and migration 0005, a unique index on `prev_hash`, so a fork fails instead of silently corrupting the chain (tested on SQLite).
- Upload checks: PDF magic bytes, binary text rejected (size cap and extension allow-list already existed).
- `GET /ready` (DB reachable and schema at migration head); dependencies pinned to tested versions (`requirements.txt`, `requirements-dev.txt`).

**Product / P1**
- Design tokens, shared UI primitives (StatCard, Badge, Provenance labels), icon navigation, skip link, sticky header, reduced-motion support.
- Executive dashboard: KPIs, 14-day sentiment trend, by-district chart (each with a "view as table" twin), alerts, topics, workflow counts, knowledge base status.
  Every panel has an honest empty state; every signal is labelled *Official record*, *Public signal* or *AI interpretation*.
- New API: `GET /intel/trend`, and `by_district` in `GET /intel/summary` (district-scoped users only see their own data; tested).
- Dependency added: `recharts` (approved).

## Restyle of existing pages (2026-12-03): done
Login, Drafts (list and detail), Intelligence, Knowledge base, Sources, Audit and Users now share the dashboard's look: common table component,
status badges, *Official record / Public signal / AI interpretation* labels, page subtitles, readable secondary text colour, and district names
instead of `#id` in alerts. No behaviour changed. Checked: typecheck, 6 vitest tests, production build; Intelligence, Users and Audit viewed in a browser.
**Not visually checked:** Drafts detail, New draft, Knowledge base and Sources (compile and typecheck only), and no screen-reader or full mobile pass on these pages.

## P2 (approved 2026-12-03): done
- **Location:** rule-based gazetteer (`app/nlp/geo.py`) finds the one district a post names (English + Devanagari, nukta-safe); several or none gives no district. Stored as `mentioned_district_id` + the matched term, separate from the source district. Dashboard and district views attribute a post to the source district, else the mentioned one. Existing posts: run `python -m app.cli reclassify-locations`.
- **Departments:** editable `departments` table (9 seeded names, unverified) and keyword rules that only *suggest* a department with the matching keywords; a Section Officer or above confirms.
- **Issues:** `issues`, `issue_posts`, `issue_events` (migration 0006). People create issues from a topic or chosen posts; district inferred only if all posts agree. Lifecycle open / monitoring / escalated / resolved / dismissed; Section Officer+ only; written reason for escalate, resolve, dismiss and reopen; stale-status clicks rejected (409); every change in the issue history and the audit log. The system never changes a status itself.
- **Priority:** 0-100, five visible components (volume, growth, negative share, source corroboration, district spread) with raw numbers and weights. A queue-ordering heuristic; weights and caps are uncalibrated.
- **Screens:** Districts (13 cards), district drill-down, Issues queue and creation from a topic, issue detail (evidence, history, "why this priority?").
- **Verified:** 130 backend tests pass (27 new, incl. district scoping, lifecycle, permissions); typecheck and build clean; Districts and Issue detail viewed in a browser against synthetic rows in a throwaway database, and the "comment required" rule seen in the UI.
- **Not verified:** the Issues list and district drill-down pages, mobile layout of the new pages, any real feed, (migration 0006 later ran on Postgres).

## P3, Option A (approved 2026-12-03): done (single organisation; no row-level tenancy)
- **Settings (Director only)** stored in the database (migration 0007), audited: four module switches (ingestion, generation, issues, districts) enforced by the server (403 when off) and hidden from the menu; AI provider and model choice. API keys are never stored or returned (only "configured / not configured"); Gemini needs a server-side key plus explicit confirmation that data leaves the premises; model names are validated. The embedding model stays environment-only (changing it invalidates vectors).
- **Usage monitoring (Director only):** counts, errors, average and 95th-percentile latency for generation, search, ingestion and sign-ins, per day and per user. No prompts, text or cost figures are stored; metering never fails the request it measures. A correct "insufficient evidence" refusal counts as a normal run.
- **Design only:** [docs/TENANCY_DESIGN.md](docs/TENANCY_DESIGN.md) lists the tables, code paths, audit-chain options, rollout and leak-test plan for real multi-organisation isolation. Not implemented, by decision.
- **Verified:** 140 backend tests (10 new: Director-only access, server-side switch enforcement, audit entries, provider rules and no secret in any response or log, metering counts, metering failure isolation); typecheck, 6 vitest tests and production build pass; Settings and Usage viewed in a browser, and the Issues menu entry disappeared after the module was switched off and the page reloaded.
- **Limits:** the menu loads module switches once per page load, so a change shows after the next navigation or reload; sign-in latency is not recorded; usage is not load-tested; settings apply to the whole installation; nothing run on Postgres.

## Deployment preparation (2026-12-03): files written, nothing deployed
Target (your decision): single VM, Docker Compose. **Written, not executed:** `backend/Dockerfile`, `frontend/Dockerfile` (+ `.dockerignore`s), `docker-compose.yml`
(only the nginx proxy publishes ports; DB on an internal network; backend/frontend unpublished; non-root, cap_drop ALL), `deploy/nginx.conf` (HTTP→HTTPS, TLS placeholders),
`.env.production.example` (placeholders only), `scripts/backup.sh|ps1`, restore runbook and launch checklist in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
**Run and passing:** `scripts/preflight.py` (rejects the example file; 4 new tests); `next build` with the new `output: "standalone"` setting.
Changes to existing files: `psycopg[binary]==3.3.9` added to `requirements.txt` (installed in the dev venv and exercised), `output: "standalone"` in `next.config.mjs`, `.gitignore` entries for secrets/certs/backups.
No credentials or production secrets were created. Your Supabase database was not touched or referenced.

PostgreSQL results are in the next section.

**Not verified (do not claim otherwise):** Docker builds and runtime, compose network isolation, nginx syntax and behaviour, TLS, HTTP→HTTPS, the base-image tags (`python:3.14-slim`, `node:24-slim`, `postgres:16`, `nginx:1.27-alpine`),
backup and restore scripts, any real-server deployment.

## Database security review (2026-12-03, requested): done on a disposable PostgreSQL 16
All database work ran on throwaway PostgreSQL 16 containers (Podman) bound to 127.0.0.1 with random passwords and tmpfs storage, destroyed afterwards. **No Supabase or other external database was contacted, read or modified; no production data was accessed; nothing was deployed.**

**1. Driver / URL consistency.** `psycopg2` was never installed or referenced anywhere in this project; the only driver is psycopg 3.3.9 (`postgresql+psycopg://`), confirmed working (engine dialect `psycopg`, connected as the restricted role). Nothing was removed. New: `postgres://` and `postgresql://` URLs (what Supabase issues) are rewritten to `postgresql+psycopg://` (`normalize_db_url`, 3 tests), because SQLAlchemy would otherwise demand psycopg2. New setting `MIGRATION_DATABASE_URL` (Alembic only).

**2. Migrations 0001-0008 reviewed (up and down; 0009 added later, see next section).** Empty DB: head to base to head, and cycles via base/0001/0003/0005/0007, all succeed. Populated DB (111 posts, 1,431 audit rows, 19 users, drafts, issues): full downgrade and upgrade succeed; rollback to 0005 and forward to 0008 preserved every row and the chain verified. Fixed earlier: 0001/0002 downgrades left enum types behind; 0008 added to block TRUNCATE. Review notes: downgrades are lossy by design (0006 drops mention columns and issue tables; 0004 drops posts/sources/topics; 0001 drops the audit log), so never downgrade below 0001 where audit history matters.

**3. Restricted role.** `deploy/db/roles.sql` (idempotent plain SQL, password via session setting, never in the file) creates `janvaani_app`: NOSUPERUSER/NOCREATEDB/NOCREATEROLE/NOBYPASSRLS, DML on data tables, **SELECT+INSERT only on `audit_logs`**, SELECT only on `alembic_version`, default privileges for future tables, no schema CREATE. Compose now runs the owner `janvaani_owner` only in a one-shot `migrate` service and for backups; the backend holds only the app credential. As that role, 22 statements are denied in tests (UPDATE/DELETE/TRUNCATE on the audit log, DISABLE/DROP TRIGGER, DROP/ALTER/RENAME TABLE, CREATE TABLE/FUNCTION/TRIGGER, OWNER TO, `SET session_replication_role`, `ALTER ROLE ... SUPERUSER`, writes to `alembic_version`); a self-GRANT is verified to grant nothing; both triggers remain enabled. **The entire application suite passes while running as this role.** `scripts/apply-roles.sh|ps1` wrap the same psql call (`-f -` with `PGOPTIONS`, run by hand through Podman); the wrappers themselves were only syntax-checked.

**4. Tamper detection (as first reviewed; the two gaps below were then addressed by migration 0009, see next section).** Verified detected: changed row (existing), deleted middle row (first bad id = the row after the gap), forged entry with a wrong hash. **Not detected, documented by tests marked `KNOWN_LIMITATION`:** deleting the newest entries (a chain cannot prove completeness) and appending a forged entry with a correctly computed hash (digest is unkeyed SHA-256 and the app role must be able to INSERT). Mitigations not built: off-database anchoring of the head hash; HMAC with a key the DB role cannot read. A database superuser can still disable triggers (the bundled `janvaani_owner` is the container's bootstrap superuser).

**5. Backup and restore.** Run by hand against a populated disposable DB: `pg_dump -Fc` then `pg_restore --no-owner --exit-on-error` into an empty database: identical row counts (1,443 audit / 111 posts / 19 users), both triggers enabled, schema at head, chain verified, roles re-appliable. **Findings fixed in the scripts/runbook:** a dump's GRANTs name `janvaani_app`, so a restore onto a cluster without that role fails (reproduced); the runbook now uses `--no-acl` then `apply-roles`. Restoring into a non-empty database fails (reproduced). `docker compose exec` re-evaluates required variables, so the scripts now set `COMPOSE_ENV_FILES`. **Still untested:** the `backup.sh`/`backup.ps1`/`apply-roles.*` wrappers as executed (no Docker; syntax-checked only), encryption, retention, off-site copy, failure alerting, point-in-time recovery, restore time at real data size.

**6. Supabase.** Supported by configuration only (DEPLOYMENT.md section 10): sslmode, pooler caveats (advisory locks are transaction-scoped; psycopg 3 prepared statements behind PgBouncer-style poolers untested), and a warning that `roles.sql` was verified on stock PostgreSQL only. Preflight warns if `DATABASE_URL` mentions Supabase. Nothing connects to it.

**7. Safe, reproducible local runs.** Default `pytest` uses a temporary SQLite file and cannot reach any server. Postgres tests are opt-in via `TEST_DATABASE_URL` (owner) and `TEST_APP_DATABASE_URL` (restricted role); both are refused unless the host is localhost and the database name ends in `_test`, and the role URL requires the owner URL (guards checked by hand). `scripts/dev-db.ps1 start|test|stop` creates and destroys the throwaway container and credentials (run end to end here; container and `.env.devdb` removed afterwards). Tamper tests simulate a DB admin through an owner session, so they stay valid when the app runs as the restricted role.

### Exact commands and results (this machine)
```
# SQLite (default; cannot reach any server)
cd backend ; .\.venv\Scripts\python -m pytest -q                    -> 157 passed, 32 skipped (Postgres-only)
# PostgreSQL, owner + restricted app role (throwaway container, 127.0.0.1)
.\scripts\dev-db.ps1 start ; .\scripts\dev-db.ps1 test ; .\scripts\dev-db.ps1 stop      -> 189 passed
#   (owner-only mode, run by hand with TEST_DATABASE_URL only: 162 passed, 27 skipped)
# Frontend
cd frontend ; npm run typecheck ; npm test ; npm run build        -> clean, 6 passed, build ok
# Role script on a disposable DB (what scripts/apply-roles.* wrap)
PGOPTIONS="-c janvaani.app_password=<generated>" psql -v ON_ERROR_STOP=1 -U <owner> -d <db> -f deploy/db/roles.sql
# Dump / restore, by hand in the container
pg_dump -U <owner> -d <db> -Fc > f.dump
pg_restore -U <owner> -d <empty_db> --no-owner --no-acl --exit-on-error < f.dump      (then roles.sql)
```

(The command list and risk list for the earlier review are superseded by the final ones below.)

## Audit-chain hardening and deployment checks (2026-12-03, option C): done
Same ground rules as above: disposable local containers only, Supabase untouched, nothing deployed, no production data. Podman machine and all containers destroyed afterwards.

**A. Keyed audit signatures + anchors (migration 0009, an approved architecture change).**
- `audit_logs.mac` = HMAC-SHA256(`AUDIT_HMAC_KEY`, entry hash). The key exists only in the backend environment (production requires it, >= 32 chars, different from `SECRET_KEY`; the `migrate` container deliberately does not get it). A party who can only INSERT, or who has the database without the key, can no longer append entries that verify. Old keys are listed in `AUDIT_HMAC_KEYS_PREVIOUS` after rotation.
- Verification (`verify_detail`) now reports why it failed: altered row, broken link, unsigned entry after signed ones, invalid signature, signed entries but no key configured. Existing entries stay in an unsigned **legacy segment** (hash-chained only; they cannot be signed retroactively because UPDATE is forbidden); counts are shown in the API, UI, CLI and PDF.
- **Anchors** (`<id>:<hash>` of the newest entry, recorded outside the database) detect removal of the newest entries: `GET /audit/anchor`, `GET /audit/verify?anchor=`, CLI `audit-anchor` / `audit-verify --anchor`, Audit page, PDF report. Procedure in docs/DEPLOYMENT.md.
- Migration uses a plain `ADD COLUMN`, not `batch_alter_table`, because a SQLite table rebuild would silently drop the append-only triggers (checked: triggers survive up/down/up on SQLite; Postgres 0009 down/up on populated data keeps rows; the old rows then count as legacy and new entries are signed).
- **Proven by tests and real runs:** forged entry with a correct hash but no or wrong signature is detected (previously a documented limitation, now fixed); key rotation; missing key; legacy then signed segments; tail deletion is invisible without an anchor and caught with one (unit tests, and through a real `pg_dump` -> restore); a wrong key fails at entry 1.
- **Remaining limits (not fixable in this design):** entries newer than your last recorded anchor can be removed without trace; whoever obtains `AUDIT_HMAC_KEY` (compromised backend/VM) can forge; key loss makes signed entries unverifiable; a 0009 downgrade discards all signatures; anchoring is a manual/cron procedure whose strength depends on where you store anchors.
- UI change (Audit page: counts, anchor display and "recorded anchor" field) passes typecheck, tests and build but **has not been viewed in a browser**.

**B. Checks that do not need Docker.**
- `scripts/check_deploy.py` statically checks 38 properties of `docker-compose.yml`, `deploy/nginx.conf`, both Dockerfiles and `.env.production.example` (only the proxy publishes ports; backend gets the restricted role, never the owner password; `migrate` has no audit key; secrets are placeholders; `FORWARDED_ALLOW_IPS` equals the proxy's fixed address; non-root users; nginx upstreams match services; TLS and redirect present; XFF overwritten). 8 tests prove it fails when each property is broken. **It is not `docker compose config`, an image build or `nginx -t`.** It found one bug in itself (comment handling), fixed.
- `scripts/restore-rehearsal.ps1` (restore into a throwaway container, re-apply the role, check head, verify hashes + signatures + optional anchor) was run on a real dump for 5 cases: valid; valid + anchor; wrong key (fails); tail-deleted dump without anchor (passes: the documented limit); tail-deleted dump with anchor (fails). It also exposed and fixed a PowerShell 5.1 quirk (`$PSScriptRoot` empty in param defaults under `-File`).
- `scripts/backup.sh` and `scripts/apply-roles.sh` were run against a **Podman-backed `docker` shim** (translates `docker compose exec -T ... db` to `podman exec`): roles applied and verified, password read from env and env-file, missing password fails, backup file produced, failed `pg_dump` removes the partial file. This is not real Docker Compose, and the `umask 077` file mode could not be checked on Windows. The `.ps1` twins and `restore-rehearsal.sh` are syntax-checked only.

### Exact commands and results (this machine, final)
```
cd backend ; .\.venv\Scripts\python -m pytest -q                                  -> 183 passed, 32 skipped (Postgres-only)
.\scripts\dev-db.ps1 start ; .\scripts\dev-db.ps1 test ; .\scripts\dev-db.ps1 stop  -> 215 passed (owner + restricted role, Postgres 16)
cd frontend ; npm run typecheck ; npm test ; npm run build                        -> clean, 6 passed, build ok
backend\.venv\Scripts\python scripts\check_deploy.py                              -> 38/38 static checks
python scripts\preflight.py --env-file .env.production.example                    -> exits 1 (5 placeholder failures), as intended
$env:AUDIT_HMAC_KEY="<key>"; .\scripts\restore-rehearsal.ps1 -Dump <dump> [-Anchor <id:hash>]
```

### Outstanding risks (final, my ordering)
1. **Real Docker Engine, a Linux VM, a real CA certificate and real client-IP behaviour are still unverified.** (Superseded in part: see "Local staging rehearsal" below; images build, stack runs under Podman + Compose client, `nginx -t` passes.)
2. **Audit evidence strength depends on operations**: key custody, anchor cadence and where anchors are kept (see limits under A). Backups are still unencrypted, un-rotated, not copied off-site and not alerted on.
3. The bundled DB's owner is a superuser; with `AUDIT_HMAC_KEY` absent from the DB side, owner compromise can still delete the newest entries between anchors and disable triggers.
4. Managed-Postgres behaviour (Supabase roles, pooler, `roles.sql`), PostgreSQL versions other than 16, and load behaviour are unverified.
5. Earlier limitations stand: per-process login throttling, no MFA, sessionStorage tokens, inline-script CSP, unvalidated NLP thresholds, unvalidated sentiment/priority/gazetteer data.

## Local staging rehearsal (2026-12-03, you chose "local staging via Podman"): done and destroyed
Not a deployment: no VM, no purchase, no production data, Supabase untouched, ports bound to 127.0.0.1 only, throwaway secrets and self-signed cert. Downloads you approved: `docker-compose.exe` v5.8.1 (34 MB, SHA-256 checked) and base images `python:3.14-slim`, `node:24-slim`, `nginx:1.27-alpine`.
- **Passed:** compose config; 3 image builds; stack start in dependency order; migrate to 0009; `apply-roles.ps1`; HTTPS, 301 redirect, headers, 404 on `/health` `/ready`, login throttle, 413 body limit; db unreachable except from the backend; restricted role denied audit-log UPDATE/DELETE/TRUNCATE/DDL from inside the backend container; unmodified `backup.ps1` then `restore-rehearsal.ps1`: head 0009, entries=8 keyed=8 legacy=0, anchor ok.
- **Teardown confirmed:** `down -v`; no janvaani containers, volumes or networks left; built images removed; throwaway cert, secrets, user file and compose binary deleted. Base images and the Podman machine were left in place (your decision to remove).
- **Caveats (not verified):** Podman is not Docker Engine; no Linux VM; no real certificate/DNS; host NAT masks client IP (10.89.1.2), so real-IP audit logging and the forwarded-header chain are untested; redirect dropped the port only due to the staging mapping; `backup.ps1` ran via a shim and file modes are unchecked; nginx master runs as root with capabilities dropped; no LLM/Ollama in staging; Audit UI not viewed in a browser; preflight not run on a localhost origin.
- **Findings from the host, not our config:** host port 8080 is used by Apache and 5432 by your own local `postgres` process; neither was touched or connected to.
- No application code changed during staging; test counts above still stand.

## Production-readiness pass: access control, cleanup, deployment review (2026-12-04, approved): done, committed locally
Ground rules kept: Supabase and any real database untouched, nothing deployed, no credentials created or stored (demo accounts lived only in a scratchpad SQLite file and are deleted).

**Access control (backend-enforced; the UI only hides what the server refuses)**
- Five roles: Super Administrator, Department Administrator, Government Official, Analyst, Reviewer / Approver. One permission matrix in `backend/app/core/permissions.py`; endpoints depend on a *permission*, not a role. `/auth/me` returns the permission list for the UI.
- Department-based accounts (`users.department_id`); district scoping retained. Department Administrators manage only users of their own department and only the roles Official / Analyst / Reviewer; other departments' accounts answer 404.
- No self-registration and no admin-chosen passwords. Provision -> one-time activation link (hash stored, 72 h, single use, shown once) -> person sets password -> administrator records a verification note -> sign-in allowed. Unverified and suspended accounts cannot sign in or use old tokens. The software cannot verify employment; the note records that a human did.
- Sessions: JWT carries `token_version`; sign-out, password change or reset, suspension, role or department change invalidate every session of that user server-side. Expired, forged and version-less tokens are rejected.
- Password change (current password required, throttled), administrator-issued reset links (2 h), profile page, constant-time login path for unknown emails, generic 401 for bad credentials (reason only in the audit log).
- Audit: login success/failure (with reason), logout, access denied (permission, method, path), password changes and resets, user create/verify/update, department changes.
- Migration `0010` (PostgreSQL role enum -> VARCHAR, role values remapped, new columns and `password_tokens`); verified up/down/up on PostgreSQL with old-role rows. Existing accounts are marked verified as of creation so nobody is locked out: **that is not re-verification; re-verify real accounts and assign departments.**
- Tests: `tests/test_accounts.py` (matrix of 15 endpoints x 5 roles + unauthenticated, lifecycle, scope, token tampering, reset, logout, audit entries). Existing tests updated for the new roles.

**Fixes and polish**
- Mobile horizontal overflow on pages with tables (visually-hidden headers escaped the scroll container); sidebar now appears from 1024 px so tablets get a usable content width; role select no longer truncated.
- Security headers were missing on unhandled-error responses; added a generic 500 handler that never leaks details (tested). CORS limited to the needed methods and headers (tested).
- Preflight falsely rejected about 0.5 % of correctly random secrets (substring "xxx"/"your_"); now prefix-anchored (tested).
- Alembic metadata now includes `app_settings`, `usage_events` and issue tables.
- Cleanup: unused imports in tests, banner comments, outdated role names in comments and UI text (Director / Section Officer), numbered comments in the report builder removed. Docstrings, security notes and "why" comments kept. PROGRESS.md kept with a banner as a historical log.
- The architecture PDF and `desktop.ini` are git-ignored (the PDF is a private document: add it deliberately if you want it in the repository).

**Not done or not verified (read before relying on this)**
- No email service: nothing is sent; administrators deliver links by hand. Self-service "forgot password" does not exist by design.
- Sign-out ends **all** sessions of the user, not just the current device. Tokens are still in sessionStorage (no httpOnly cookie), login throttling is per process, no MFA.
- A creator may verify the accounts they provision (a second person is only forbidden for self-verification). A two-person rule would need a decision.
- Department membership gates *administration*, not data: dashboards, issues and drafts are scoped by district only. Department-level data isolation is not built.
- `auth.access_denied` is written for every refusal; a client hammering a forbidden endpoint can add many audit rows (no rate limit on that path).
- On SQLite the new foreign keys (`department_id`, `verified_by`, `created_by`) are not enforced (PostgreSQL has them); SQLite is development-only. Downgrading 0010 on SQLite with data was not tested.
- Frontend: only the Users, login, reset and layout paths were seen in a browser; no automated browser (E2E) tests; the new pages have no component tests.
- Docker, nginx, TLS and Podman results are from the earlier staging rehearsal (before this work); the images were not rebuilt after the access-control change.

## Known limitations (read before relying on any number)
- **Sentiment** is a keyword lexicon (`lexicon-v1`), not validated; recall is low. The dashboard says so.
- **Language:** Garhwali and Kumaoni cannot be told apart from Hindi; Hinglish in Latin script is reported as English.
- **District** comes from the source's configured district, else from a district named in the text by an unreviewed gazetteer. A post naming a place is not proof the event happened there; posts naming none or several stay "Not assigned".
- **Departments and priority weights** are unreviewed starting values; confirm department names with the departments and tune weights with reviewers on real cases.
- **Alerts** are rules on counts, not predictions; **topics** are clusters whose parameters were tuned on 68 posts only.
- **RAG** relevance floor (0.55 for BGE-M3) was calibrated on a small sample. Search is a full scan: about 0.1 s at 2,000 chunks, 0.6 s at 10,000, 1.6 s at 30,000 (measured); plan pgvector or an index beyond roughly 20,000 chunks.
- **Sessions:** token in sessionStorage, 60-minute life, no refresh or revocation. Recommended: httpOnly cookie before production.
- **CSP** for the frontend allows inline scripts (Next.js requirement without nonces).
- **Throttling** is per process and does not stop a distributed attack on one account; no MFA.
- **Postgres:** validated on a disposable PG 16 (see Database security review); not under load. Audit chain: signed entries (0009); newest-entry deletion is caught only against a recorded anchor.
- PDF report cannot show Devanagari (shown as `\uXXXX`).

## Not started (needs your decision or later tranches)
- **P1 remainder:** assistant chat screen, settings page, document-management screen, issue-monitoring view (new screens; existing pages are restyled).
- **P2 remainder:** validation of the gazetteer, department rules and priority weights against a labelled sample; official weather/road/disaster context (only from documented sources); no prediction or emergency alerting is planned without validation.
- **P3 remainder:** real multi-organisation isolation (see the design doc; needs a second organisation to justify it). No billing or payments are planned.
- Running and validating the Docker/Postgres files above, backup scheduling, structured JSON logging, Redis-backed throttling.
- Social connectors (X, Reddit, WhatsApp) need credentials and a policy decision; weather/disaster/road feeds only from documented official sources.

## Decisions still open (yours)
1. Multi-department model: add a `departments` table now (IPRD seeded) or defer.
2. Deployment target (suggested: Docker Compose with Postgres and a reverse proxy). Nothing will be deployed without your approval.
3. Token storage: move to httpOnly cookie sessions before production?

## Actions only you can take
- Provide a staging host or approve local Docker/Postgres use for testing.
- Review the Hindi lexicon with a native speaker; supply a labelled sample for validating sentiment, topic and retrieval thresholds.
- Decide what data may be sent to external LLMs (Gemini is opt-in and off by default).
