# Multi-organisation design (proposal, NOT implemented)

Status: design only, written 2026-12-03. Nothing here exists in the code. The platform serves one organisation (IPRD Uttarakhand).
Build this only when a second organisation is real: a half-applied tenancy layer gives false assurance, and one missed filter leaks data.

## What "tenant" means here
- **Organisation** (new): a body that uses the platform (e.g. IPRD Uttarakhand, another department or state). The unit of isolation.
- **Department** (exists, migration 0006): a subject area an issue concerns (Water, Roads...). It is configuration *inside* an organisation, not a tenant.
  Departments would gain `organization_id`.
- **District** is shared reference data (the 13 districts); it stays global.

## Recommended isolation model
Shared database, shared schema, `organization_id` on every tenant-owned row, enforced in one place plus tests, with
PostgreSQL row-level security as a second layer. Separate databases per organisation is stronger but multiplies migrations, backups
and operations; choose it only if an organisation demands physical separation.

## Tables that would need `organization_id` (NOT NULL after backfill)
users, sources, posts, topics, documents, chunks (via document), drafts, draft_revisions (via draft), issues, issue_posts and issue_events (via issue),
departments, app_settings (key becomes `(organization_id, key)`), usage_events, audit_logs.

## Every code path that must be scoped (current locations)
| Area | Where | Change |
|---|---|---|
| Visibility rules | `nlp/alerts.py::visible_filter` (posts, sources, topics) | add the organisation condition inside this one function |
| Alerts / summary / trend / district overview | `nlp/alerts.py`, `api/intel.py`, `api/issues.py` | route through the scoped helpers |
| Retrieval | `ai/rag.py::search`, `/knowledge/*` | restrict documents and chunks; vectors of different organisations must never share a search |
| Topics | `nlp/topics.py::rebuild_topics` (currently global, wholesale delete) | rebuild per organisation, never across |
| Drafts, issues | `api/drafts.py`, `api/issues.py` | scope list, get, mutate; also `resolve_district` |
| Users | `api/routes.py` (list, create, update) | a Director manages only their own organisation |
| Audit | `services/audit.py`, `/audit`, `/audit/verify`, PDF report | see below |
| Settings, usage | `services/appsettings.py`, `services/usage.py`, `api/admin.py` | key by organisation |
| Auth | `core/security.py`, `api/deps.py`, `api/routes.py::login` | token carries `org`; email unique per organisation or globally (decide); rate-limit key includes organisation |
| CLI | `app/cli.py` (`ingest`, `create-user`, `reclassify-locations`) | require `--org`; ingest iterates organisations |
| Feeds | `ingest/pipeline.py` | a source belongs to one organisation; dedup stays per source |

## Audit chain
Recommended: one hash chain **per organisation**, so an organisation's Director can verify and export only their own records.
That means the unique index on `prev_hash` becomes `(organization_id, prev_hash)`, the Postgres advisory lock is taken per organisation,
and `GENESIS` is per organisation. Platform-operator actions (creating an organisation) would go to a separate operator chain.
The alternative, one global chain, is simpler but lets a verification or export touch other organisations' entries.

## Rollout plan
1. Add `organizations`; seed one row for IPRD.
2. Add `organization_id` columns as nullable; backfill all existing rows to the IPRD row; then set NOT NULL and add indexes.
3. Introduce a single `scoped(db, user)` helper and replace direct queries; ban unscoped model queries in review.
4. Enable Postgres RLS policies keyed on a per-request setting; the application role must not own the tables.
5. Cross-organisation tests (below) must pass before a second organisation is created.

## Leak test plan (required, not yet written)
Create organisations A and B, each with a user of every role, a source, posts, topics, a document, a draft, an issue, settings and usage rows.
For **every** read and write endpoint, assert that a user of B receives 404 (never 403, which would confirm existence) for A's ids and
sees none of A's rows in any list, count, summary, search result, alert, report, export or audit view. Include: retrieval with a query
that matches only A's document; topic rebuild by A not touching B's topics; a token minted for A used against B's ids; the CLI; and
the audit verification of each chain.

## Open decisions for whoever commissions this
- Is the email address unique across the platform or per organisation?
- Does an organisation need its own AI-provider settings and its own data-retention rules?
- Who is the platform operator and what may they see (ideally nothing inside an organisation)?
- Physical separation requirements (separate database or server) for any organisation.
