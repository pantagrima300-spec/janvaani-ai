"""Operator CLI. First administrator: `python -m app.cli create-user --email ... --name ... --role super_admin`.

The password is read from a prompt (never a CLI argument, so it stays out of shell history). Accounts created here are marked
verified: anyone who can run this on the server is already the trust anchor. Everyone else is provisioned through the
Users page, which requires an administrator to record verification before first sign-in.
"""
import argparse
import getpass
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.passwords import check_password
from app.core.security import hash_password
from app.models.intel import Department
from app.models.user import District, Role, User, utcnow
from app.services import audit


def create_user(args: argparse.Namespace) -> int:
    try:
        args.email = TypeAdapter(EmailStr).validate_python(args.email)
    except ValidationError as e:
        print(f"Invalid email: {e.errors()[0]['msg']}", file=sys.stderr)
        return 1
    pw = getpass.getpass("Password (min 10 chars): ")
    problem = check_password(pw, args.email)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    with SessionLocal() as db:
        district_id = None
        if args.district:
            d = db.scalar(select(District).where(District.code == args.district.upper()))
            if not d:
                print(f"Unknown district code {args.district}", file=sys.stderr)
                return 1
            district_id = d.id
        department_id = None
        if args.department:
            dep = db.scalar(select(Department).where(Department.code == args.department.upper()))
            if not dep:
                print(f"Unknown department code {args.department}", file=sys.stderr)
                return 1
            department_id = dep.id
        elif Role(args.role) != Role.SUPER_ADMIN:
            print("--department is required for every role except super_admin", file=sys.stderr)
            return 1
        if db.scalar(select(User).where(User.email == args.email.lower())):
            print("A user with this email already exists", file=sys.stderr)
            return 1
        u = User(email=args.email.lower(), full_name=args.name, hashed_password=hash_password(pw), role=Role(args.role),
                 district_id=district_id, department_id=department_id, verified_at=utcnow(), password_changed_at=utcnow())
        db.add(u)
        db.flush()
        audit.record(db, "user.create", None, "user", u.id, "cli", {"email": u.email, "role": args.role, "department_id": department_id, "bootstrap": True})
        db.commit()
        print(f"Created user {u.id} <{u.email}> as {args.role}")
    return 0


def ingest_all(args: argparse.Namespace) -> int:
    """Fetch every active source once. Schedule with cron / Windows Task Scheduler (Celery is not set up yet)."""
    from app.ingest.pipeline import ingest_source
    from app.models.intel import Source

    failed = 0
    with SessionLocal() as db:
        for s in db.scalars(select(Source).where(Source.is_active.is_(True))).all():
            r = ingest_source(db, s)
            failed += bool(r.error)
            print(f"{s.name}: fetched={r.fetched} new={r.new}" + (f" ERROR={r.error}" if r.error else ""))
        audit.record(db, "ingest.cli_run", None, None, None, "cli", {"failed_sources": failed})
        db.commit()
    return 1 if failed else 0


def reclassify_locations(args: argparse.Namespace) -> int:
    """Fill `mentioned_district_id` for posts that have none (e.g. ingested before migration 0006). Idempotent."""
    from app.models.intel import Post
    from app.nlp.geo import detect_district

    with SessionLocal() as db:
        ids = {d.code: d.id for d in db.scalars(select(District)).all()}
        changed = scanned = 0
        for p in db.scalars(select(Post).where(Post.mentioned_district_id.is_(None))).all():
            scanned += 1
            hit = detect_district(f"{p.title}. {p.text}")
            if hit:
                p.mentioned_district_id, p.mention_term = ids[hit[0]], hit[1]
                changed += 1
        audit.record(db, "posts.reclassify_locations", None, None, None, "cli", {"scanned": scanned, "assigned": changed})
        db.commit()
    print(f"Scanned {scanned} posts; assigned a district to {changed}.")
    return 0


def audit_anchor(args) -> int:
    with SessionLocal() as db:
        a = audit.current_anchor(db)
    if not a:
        print("audit log is empty", file=sys.stderr)
        return 1
    print(f"{a[0]}:{a[1]}")
    print(f"entries={a[2]}  (record the first line outside the database)", file=sys.stderr)
    return 0


def audit_verify(args) -> int:
    parsed = None
    if args.anchor:
        try:
            parsed = audit.parse_anchor(args.anchor)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
    with SessionLocal() as db:
        r = audit.verify_detail(db, parsed)
    print(f"{'OK' if r.ok else 'FAILED'}: entries={r.entries} keyed={r.keyed_entries} legacy_unkeyed={r.legacy_entries} head={r.head_id}"
          + (f" anchor={r.anchor_status}" if r.anchor_status else ""))
    if not r.ok:
        print(f"first bad entry: {r.first_bad_id}; {r.reason}", file=sys.stderr)
    return 0 if r.ok else 1


def main() -> int:
    p = argparse.ArgumentParser(prog="app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-user")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--role", required=True, choices=[r.value for r in Role])
    c.add_argument("--district", help="district code; omit for state-level user")
    c.add_argument("--department", help="department code (see the departments table, e.g. IPRD); required except for super_admin")
    c.set_defaults(fn=create_user)
    sub.add_parser("ingest").set_defaults(fn=ingest_all)
    sub.add_parser("reclassify-locations").set_defaults(fn=reclassify_locations)
    sub.add_parser("audit-anchor", help="print the audit-chain anchor to record outside the database").set_defaults(fn=audit_anchor)
    v = sub.add_parser("audit-verify", help="verify the audit chain (exit 1 if broken); optionally against a recorded anchor")
    v.add_argument("--anchor", help="<id>:<hash> recorded earlier; detects removal of the newest entries")
    v.set_defaults(fn=audit_verify)
    a = p.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
