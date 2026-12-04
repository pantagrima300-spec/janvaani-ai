"""Role-based access control: the single source of truth for what each role may do.

Endpoints depend on a permission (`require_permission`), never on a role name, and the frontend receives the user's permission
list from `/auth/me`, so the two cannot drift apart. Authorisation is always enforced by the backend.
"""
import enum


class Role(str, enum.Enum):
    SUPER_ADMIN = "super_admin"
    DEPARTMENT_ADMIN = "department_admin"
    OFFICIAL = "official"
    ANALYST = "analyst"
    REVIEWER = "reviewer"

    @property
    def label(self) -> str:
        return {
            "super_admin": "Super Administrator", "department_admin": "Department Administrator",
            "official": "Government Official", "analyst": "Analyst", "reviewer": "Reviewer / Approver",
        }[self.value]


class Perm(str, enum.Enum):
    DRAFT_WRITE = "draft.write"          # create, edit and submit own drafts
    DRAFT_REVIEW = "draft.review"        # level 1: forward or return a draft
    DRAFT_APPROVE = "draft.approve"      # level 2: approve / reject, and publish
    DRAFT_EXPORT = "draft.export"        # export approved drafts
    OPERATIONS = "operations.run"        # ingestion, topic rebuild, issue handling, knowledge upload
    SYSTEM_ADMIN = "system.admin"        # sources, districts, AI/feature settings, usage, knowledge deletion
    AUDIT_VIEW = "audit.view"
    USERS_MANAGE = "users.manage"        # any user in any department
    USERS_MANAGE_DEPARTMENT = "users.manage_department"  # users of the actor's own department only
    DEPARTMENT_SETTINGS = "department.settings"


ROLE_PERMISSIONS: dict[Role, frozenset[Perm]] = {
    Role.SUPER_ADMIN: frozenset(Perm),
    Role.DEPARTMENT_ADMIN: frozenset({Perm.DRAFT_WRITE, Perm.DRAFT_REVIEW, Perm.DRAFT_EXPORT, Perm.OPERATIONS,
                                      Perm.USERS_MANAGE_DEPARTMENT, Perm.DEPARTMENT_SETTINGS}),
    Role.OFFICIAL: frozenset({Perm.DRAFT_WRITE, Perm.DRAFT_EXPORT, Perm.OPERATIONS}),
    Role.ANALYST: frozenset({Perm.DRAFT_WRITE}),
    Role.REVIEWER: frozenset({Perm.DRAFT_REVIEW, Perm.DRAFT_APPROVE, Perm.DRAFT_EXPORT}),
}

# Roles a department administrator may grant or manage. Administrator roles are granted only by a Super Administrator.
DEPARTMENT_ASSIGNABLE = frozenset({Role.OFFICIAL, Role.ANALYST, Role.REVIEWER})


def permissions_of(role: Role) -> frozenset[Perm]:
    return ROLE_PERMISSIONS[role]


def has(role: Role, perm: Perm) -> bool:
    return perm in ROLE_PERMISSIONS[role]
