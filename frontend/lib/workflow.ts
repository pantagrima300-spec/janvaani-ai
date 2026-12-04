import type { Draft, Permission, Role, User } from "./types";

export const ROLE_LABEL: Record<Role, string> = {
  super_admin: "Super Administrator", department_admin: "Department Administrator", official: "Government Official",
  analyst: "Analyst", reviewer: "Reviewer / Approver",
};
export const ROLE_HELP: Record<Role, string> = {
  super_admin: "Full access: all departments, users, audit log and system settings.",
  department_admin: "Manages accounts and settings of one department; reviews drafts; runs operations.",
  official: "Creates drafts, handles issues, ingests sources and uploads documents.",
  analyst: "Reads dashboards and intelligence; creates drafts.",
  reviewer: "Reviews and approves drafts; cannot author or administer.",
};
export const STATUS_LABEL: Record<Draft["status"], string> = {
  draft: "Draft", pending_review: "Awaiting review", pending_approval: "Awaiting approval", approved: "Approved", published: "Published",
};
export const FORMAT_LABEL: Record<Draft["format"], string> = {
  press_note: "Press note", whatsapp_bulletin: "WhatsApp bulletin", social_thread: "Social thread",
};

export const LANGUAGES: Record<string, string> = { en: "English", hi: "Hindi", gbm: "Garhwali", kfy: "Kumaoni" };

/** Roles a department administrator may grant; everything else is Super Administrator only. */
export const DEPARTMENT_ASSIGNABLE: Role[] = ["official", "analyst", "reviewer"];

/** UX only: the server sends the permission list and enforces every rule itself. */
export const can = (u: User | null, perm: Permission) => !!u && u.permissions.includes(perm);
export const canManageUsers = (u: User | null) => can(u, "users.manage") || can(u, "users.manage_department");

export type Action = "edit" | "submit" | "review" | "approve" | "publish" | "export";

/** UX hint only. The backend enforces every one of these rules (and returns 403/409 if the UI is wrong). */
export function availableActions(u: User | null, d: Draft): Action[] {
  if (!u) return [];
  const out: Action[] = [];
  const author = u.id === d.created_by;
  if (d.status === "draft" && author) out.push("edit", "submit");
  if (d.status === "pending_review" && can(u, "draft.review") && !author) out.push("edit", "review");
  if (d.status === "pending_approval" && can(u, "draft.approve") && !author && u.id !== d.reviewed_by) out.push("approve");
  if (d.status === "approved" && can(u, "draft.approve")) out.push("publish");
  if ((d.status === "approved" || d.status === "published") && can(u, "draft.export")) out.push("export");
  return out;
}
