import { describe, expect, it } from "vitest";
import { errorMessage } from "@/lib/api";
import type { Draft, Permission, Role, User } from "@/lib/types";
import { availableActions, can, canManageUsers } from "@/lib/workflow";

const PERMS: Record<Role, Permission[]> = {
  super_admin: ["draft.write", "draft.review", "draft.approve", "draft.export", "operations.run", "system.admin", "audit.view", "users.manage", "users.manage_department", "department.settings"],
  department_admin: ["draft.write", "draft.review", "draft.export", "operations.run", "users.manage_department", "department.settings"],
  official: ["draft.write", "draft.export", "operations.run"],
  analyst: ["draft.write"],
  reviewer: ["draft.review", "draft.approve", "draft.export"],
};
const user = (id: number, role: Role): User => ({
  id, email: `u${id}@t.in`, full_name: "x", role, district_id: null, department_id: 1, is_active: true, status: "active",
  permissions: PERMS[role], verified_at: "", last_login_at: null, created_at: "",
});
const draft = (over: Partial<Draft>): Draft => ({
  id: 1, title: "t", body: "b", format: "press_note", language: "en", status: "draft", version: 1, district_id: null,
  created_by: 1, reviewed_by: null, approved_by: null, last_comment: null, sources: null, created_at: "", updated_at: "", ...over,
});

describe("availableActions (mirrors backend rules)", () => {
  it("author can edit/submit own draft only", () => {
    expect(availableActions(user(1, "analyst"), draft({}))).toEqual(["edit", "submit"]);
    expect(availableActions(user(2, "analyst"), draft({}))).toEqual([]);
  });
  it("reviewers review others' drafts, never their own", () => {
    const d = draft({ status: "pending_review" });
    expect(availableActions(user(2, "department_admin"), d)).toEqual(["edit", "review"]);
    expect(availableActions(user(2, "reviewer"), d)).toEqual(["edit", "review"]);
    expect(availableActions(user(1, "department_admin"), d)).toEqual([]);
    expect(availableActions(user(3, "analyst"), d)).toEqual([]);
    expect(availableActions(user(3, "official"), d)).toEqual([]);
  });
  it("approver must differ from author and reviewer, and a department admin cannot approve", () => {
    const d = draft({ status: "pending_approval", reviewed_by: 2 });
    expect(availableActions(user(9, "reviewer"), d)).toEqual(["approve"]);
    expect(availableActions(user(9, "super_admin"), d)).toEqual(["approve"]);
    expect(availableActions(user(1, "reviewer"), d)).toEqual([]);
    expect(availableActions(user(2, "reviewer"), d)).toEqual([]);
    expect(availableActions(user(9, "department_admin"), d)).toEqual([]);
  });
  it("publish needs approval rights; export needs export rights", () => {
    const d = draft({ status: "approved" });
    expect(availableActions(user(9, "reviewer"), d)).toEqual(["publish", "export"]);
    expect(availableActions(user(2, "department_admin"), d)).toEqual(["export"]);
    expect(availableActions(user(3, "official"), d)).toEqual(["export"]);
    expect(availableActions(user(3, "analyst"), d)).toEqual([]);
  });
  it("no user, no actions", () => expect(availableActions(null, draft({}))).toEqual([]));
});

describe("permission helpers", () => {
  it("reads the server-provided permission list", () => {
    expect(can(user(1, "analyst"), "audit.view")).toBe(false);
    expect(can(user(1, "super_admin"), "audit.view")).toBe(true);
    expect(can(null, "draft.write")).toBe(false);
  });
  it("user management is for administrators only", () => {
    expect(canManageUsers(user(1, "super_admin"))).toBe(true);
    expect(canManageUsers(user(1, "department_admin"))).toBe(true);
    expect(canManageUsers(user(1, "official"))).toBe(false);
    expect(canManageUsers(user(1, "reviewer"))).toBe(false);
  });
});

describe("errorMessage", () => {
  it("handles string, validation-array and unknown bodies", () => {
    expect(errorMessage({ detail: "Nope" }, "f")).toBe("Nope");
    expect(errorMessage({ detail: [{ loc: ["body", "title"], msg: "too short" }] }, "f")).toBe("title: too short");
    expect(errorMessage(null, "fallback")).toBe("fallback");
  });
});
