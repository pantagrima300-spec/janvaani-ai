> Historical development log. It predates the five-role access model and the account workflow; see PROJECT_STATUS.md for the current state.

# JanVaani AI — Development Progress

Source of truth: `JanVaani AI System Architecture & Implementation Report (1).pdf`.

## Status: backend 85 pytest + frontend 6 vitest passing

## Done: backend foundation
- Backend foundation (`backend/`): FastAPI app, env-based config (no default secret in production), SQLAlchemy 2 + Alembic.
- Migration `0001`: `districts` (13 Uttarakhand districts seeded), `users`, `audit_logs`.
- Auth: bcrypt passwords, JWT login, `/auth/me`.
- RBAC: PR Analyst < Section Officer < Director IPRD (PDF §7). Director manages users/districts and reads the audit log.
- Audit log: append-only (DB triggers block UPDATE/DELETE) plus SHA-256 hash chain; `/audit/verify` detects tampering even if triggers are dropped. Logs login success/failure, user and district changes with IP and diffs.

## Done: draft approval workflow (migration `0002`, 18 tests total passing)
- `drafts` + `draft_revisions` (every save keeps a unified diff). Formats: press note, WhatsApp bulletin, social thread.
- Flow: draft → (author) submit → pending_review → (Section Officer+) forward/return → pending_approval → (Director) approve/reject → approved → publish. Return/reject need a comment and send the draft back to `draft`.
- Edit rules: author while `draft`; a non-author Section Officer+ while `pending_review`; locked afterwards. Optimistic concurrency via `expected_version`.
- Separation of duties: reviewer ≠ author; approver ≠ author and ≠ reviewer.
- District scoping enforced: district-bound users only see/create their own district (404 otherwise); state-level users see all.
- Export only for approved/published drafts (Section Officer+). Every transition is audit-logged.
- `publish` only sets the status; no external channel is integrated.

## Done: knowledge base + RAG (migration `0003`, 36 tests total passing)
- `documents`/`chunks`; upload .pdf/.txt/.md (Section Officer+, ≤10 MB, sha256 dedup, scanned PDFs rejected — no OCR), Hindi-aware chunking, delete (Director only, audited).
- Embeddings: BGE-M3 via Ollama when pulled (`ollama pull bge-m3`), else a lexical **hashing fallback (not semantic)**. `/knowledge/status` reports which is active and chunks needing re-index (vectors from different models are never compared).
- Vector store: DB-backed, numpy cosine, behind `app/ai/rag.py::search`. **This is not Chroma/pgvector** (not installable-tested here); swap before large scale. Latency not benchmarked (PDF target <500 ms is unverified).
- Visibility: state-wide docs readable by all; district docs only by that district + state-level users.
- Generation (`POST /knowledge/generate`, Ollama llama3 default, Gemini opt-in): guardrails in code — relevance floor (LLM never called if no sources), mandatory `[n]` citations that must exist, every number must appear in cited sources. Output is a normal `draft` with `sources`; refusals are audited.
- Verified live with local `llama3`: the first prompt was rejected for missing citations; after a prompt fix it produced a cited draft (~20 s on this CPU).
- **Known gaps:** guardrails don't verify that each sentence is *semantically* supported (the live run cited `[1]` on an added, unsourced sentence and prefixed "Here is the draft…"); human review stays mandatory. Garhwali/Kumaoni generation is untested. (Score threshold since calibrated, see BGE-M3 section.)

## Done: frontend (`frontend/`, Next.js 16 + TypeScript + Tailwind 4; typecheck + build clean, 6 vitest tests)
- Screens: login, dashboard (status counts, "needs your action", KB health), drafts list/filter, new draft, draft detail (edit, submit, review, approve/reject, publish, export, sources, diff history), knowledge base (upload, documents, search, generate), audit log (filter, paging, chain verify; Director), users (create, role, deactivate; Director). Role-aware navigation; loading/error/empty states; responsive.
- `/api` is proxied to the backend by Next (`BACKEND_URL`, default `http://127.0.0.1:8000`), proxy timeout 180 s.
- Verified in a real browser against a throwaway DB: analyst → officer → director full workflow, audit trail, chain verification, UI upload, search, refusal and live llama3 generation, phone-width layout.
- Bugs found and fixed during that run: (1) a user with a reserved-TLD email made `/auth/me` return 500 (response model re-validated stored email); CLI now validates emails; regression test added. (2) Next's 30 s proxy timeout killed slow LLM generation while the backend still created the draft. (3) LLM chat preamble ("Here is the draft:") is now stripped.
- **Not done / limits:** no WebSocket live updates (no backend feed exists yet); token kept in sessionStorage (move to httpOnly cookie for production); no browser-automated regression suite (verification above was manual); drafts show author/reviewer as `user #id` (no name lookup for non-Directors); no ingestion/NLP/analytics screens (modules don't exist yet).

## Done: RSS ingestion + NLP (migration `0004`; backend now 75 pytest passing)
- **Ingestion:** RSS 2.0 + Atom only. `app/ingest/`: SSRF-hardened fetcher (blocks non-http(s), credentials, loopback/private/link-local/metadata addresses, re-validates every redirect, 5 MB / 15 s caps), defusedxml parsing (XXE/entity bombs rejected), HTML stripping, per-source dedup, errors recorded on the source (never raised). Sources are Director-managed; Section Officer+ can run ingestion (UI button, `POST /intel/ingest-all`, or `python -m app.cli ingest` for cron/Task Scheduler).
- **NLP (`app/nlp/`):** script-based language (`en`/`hi`/`mixed`/`und`); lexicon sentiment baseline `lexicon-v1` (EN+HI); BERTopic-*style* topics (embedding → DBSCAN cosine → c-TF-IDF labels) clustered per district partition; rule-based alerts (emerging / volume spike / negativity rise) computed on demand; "related official passages" for a post (retrieval aid, explicitly not a true/false verdict).
- **UI:** Intelligence page (summary, alerts, topics, filterable posts, fact-check lookup, fetch/rebuild buttons) and Sources page (Director). Verified in a browser with live BBC World and BBC Hindi feeds; the cloud-metadata URL was rejected in the UI.
- **Real-data findings (68 live BBC posts):** hashing embedder cannot cluster varied text: eps ≥0.7 lumps everything by language, so the fallback default is a conservative 0.6 (25/59 clustered, 4 plausible topics). Lexicon missed violence vocabulary until a few terms were added (still low recall). First-fetch backlog fills the alert baseline, so alerts are only meaningful after days of history.
- **NOT implemented / gaps vs the PDF:** Celery/Redis queue (not installed here; CLI + cron instead); DistilBERT sentiment (no torch); real BERTopic; Garhwali/Kumaoni identification (no labelled data; Devanagari is reported as `hi`; Romanised Hindi reports `en`); X/Reddit/Playwright/WhatsApp connectors (credentials/later phase); sentiment lexicon unreviewed by a native speaker and unmeasured against labelled data (the tests are synthetic sanity checks, not accuracy); SSRF check has a DNS-rebinding window (use an egress allow-list in production); `topics/rebuild` is global and state-level only.

## Done: BGE-M3 installed and calibrated (`ollama pull bge-m3`; 1.2 GB; backend 77 pytest)
- `EMBEDDING_BACKEND=auto` now selects `ollama:bge-m3` on this machine; the "keyword matcher" warning disappears. Existing chunks/posts embedded with `hashing-v1` are NOT searched/clustered until re-uploaded/re-ingested (status endpoint shows `chunks_needing_reindex`).
- **Topic clustering (68 live BBC posts):** clusters are now cross-lingual (e.g. Buffett EN+HI together, Ukraine EN+HI, delimitation bills EN+HI). eps sweep 0.25-0.6: 0.4 gives 4 clean topics (26/59 clustered); 0.5 starts merging unrelated stories (Huang + Kyiv); ≥0.55 lumps. Default stays 0.4. Evidence: one small news sample only.
- **RAG threshold:** relevant/paraphrase/Hindi-query scores 0.615-0.78, unrelated 0.23-0.32, on-topic-but-absent 0.41-0.45 → default raised 0.45 → **0.55**. Evidence: 4 synthetic documents, 11 queries. Must be re-checked on real gazettes.
- **Live generation (llama3 + BGE-M3):** Hindi request over a Hindi document → faithful, cited Hindi draft; English request retrieved the Hindi document (cross-lingual) and produced a cited English draft. Fixes made: strip chat postamble ("Let me know…"), number guard now script-independent (Devanagari digits).
- Still true: guardrails cannot prove each sentence is supported; human review remains mandatory.

## Done: audit compliance PDF (`GET /api/v1/audit/report.pdf`; backend 85 pytest)
- Director only. Filters: `date_from`/`date_to` (IST calendar days, inclusive), `action`, `user_id`, `limit` (default 2000, max 5000; truncation to the oldest entries is declared in the PDF). Content: report details (who/when/filters), integrity verdict from a FULL hash-chain verification (VERIFIED, or FAILED with the first broken entry) plus the full chain-head hash, summary by action, and an entries table (time in IST, user, action, entity, IP, details, first 16 hash chars) with repeating headers and "Page X of Y". Each export is itself audited (`audit.export`).
- UI: Audit page has date inputs + "Download PDF report" (honours the current action filter). Verified in a browser (real blob download, filename from the server, export logged) and the rendered pages were inspected visually.
- **Limits:** built-in PDF fonts cannot draw Devanagari, so non-Latin text in details appears as backslash-u escapes (bundle a Noto Devanagari font to fix); the PDF is not digitally signed and cannot prove itself (re-run `/audit/verify` against the database); only the first 16 hash characters per row are printed; a 1,200-entry report generates in seconds in tests, larger volumes not benchmarked. The Phase-2 *letterhead press-release PDF* from the architecture is NOT built.

## Run frontend
```powershell
cd frontend
npm install
npm run build; npm start        # or: npm run dev   (needs the backend on :8000)
npm run typecheck; npm test
```

## Run
```powershell
cd backend
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m app.cli create-user --email you@example.in --name "Your Name" --role director_iprd
.\.venv\Scripts\python -m uvicorn app.main:app --reload     # docs at /docs
.\.venv\Scripts\python -m pytest -q
```

## Assumptions / limitations
- Only the three PDF roles exist; the Director IPRD also administers users.
- Dev DB is SQLite; Postgres trigger DDL is written but NOT yet tested (no Postgres on this machine).
- Audit chain head can race under concurrent writers; needs a Postgres advisory lock before production.
- No login rate limiting yet. No AES-256 at-rest or TLS config yet (deployment layer).
- District scoping is enforced on drafts only; future data (posts, topics) must reuse the same rule.
- Drafts are human-written; `sources` column is reserved for RAG citations.

## Not started
X/Reddit/Playwright/WhatsApp connectors, Celery/Redis queue, DistilBERT sentiment, real BERTopic, Garhwali/Kumaoni ID,
letterhead press-release PDF, WebSocket live feed, Docker/K8s manifests, deployment docs.

## Next step
1) Re-validate the thresholds below on real IPRD documents/posts (current values come from small samples). 2) Deployment: Dockerfiles, K8s manifests, Postgres (test the audit trigger DDL), README/setup docs. 3) Letterhead press-release PDF (PDF Phase 2) and Devanagari font bundling.
