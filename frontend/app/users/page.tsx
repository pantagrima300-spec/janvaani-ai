"use client";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, Spinner, Table, fmtDate, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { AccountStatus, Department, District, IssuedToken, ProvisionResult, Role, User } from "@/lib/types";
import { DEPARTMENT_ASSIGNABLE, ROLE_HELP, ROLE_LABEL, can } from "@/lib/workflow";

const STATUS: Record<AccountStatus, { label: string; tone: "good" | "warn" | "bad" }> = {
  active: { label: "Active", tone: "good" }, pending_verification: { label: "Pending verification", tone: "warn" }, suspended: { label: "Suspended", tone: "bad" },
};

function LinkBox({ title, email, token, onClose }: { title: string; email: string; token: IssuedToken; onClose: () => void }) {
  const link = `${window.location.origin}/reset#token=${token.token}`;
  const [copied, setCopied] = useState(false);
  return (
    <Card title={title}>
      <p className="text-sm">One-time link for <strong>{email}</strong>. It is shown <strong>only now</strong>, works once, and expires {fmtDate(token.expires_at)}.
        Deliver it through a channel you trust (in person, or the person&apos;s official phone), never a public chat.</p>
      <input readOnly aria-label="One-time link" className={`${inputCls} mt-3 font-mono text-xs`} value={link} onFocus={(e) => e.currentTarget.select()} />
      <div className="mt-3 flex gap-2">
        <Button variant="secondary" onClick={() => { navigator.clipboard?.writeText(link).then(() => setCopied(true)).catch(() => undefined); }}>{copied ? "Copied" : "Copy link"}</Button>
        <Button variant="ghost" onClick={onClose}>I have delivered it</Button>
      </div>
    </Card>
  );
}

export default function UsersPage() {
  const { user: me } = useAuth();
  const superAdmin = can(me, "users.manage");
  const users = useLoad(() => api<User[]>("/users"));
  const districts = useLoad(() => api<District[]>("/districts"));
  const departments = useLoad(() => api<Department[]>("/departments"));
  const roles = (superAdmin ? (Object.keys(ROLE_LABEL) as Role[]) : DEPARTMENT_ASSIGNABLE);
  const [f, setF] = useState({ email: "", full_name: "", role: "official" as Role, department_id: "", district_id: "" });
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [issued, setIssued] = useState<{ title: string; email: string; token: IssuedToken } | null>(null);
  const [verifying, setVerifying] = useState<User | null>(null);
  const [note, setNote] = useState("");
  const dname = (id: number | null) => (id == null ? "State-level" : districts.data?.find((d) => d.id === id)?.name ?? `#${id}`);
  const depName = (id: number | null) => (id == null ? "All departments" : departments.data?.find((d) => d.id === id)?.name ?? `#${id}`);
  const departmentValue = superAdmin ? f.department_id : String(me?.department_id ?? "");
  const needsDepartment = f.role !== "super_admin";

  async function create(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null); setOk(null); setIssued(null);
    try {
      const r = await api<ProvisionResult>("/users", { method: "POST", json: {
        email: f.email.trim(), full_name: f.full_name.trim(), role: f.role,
        department_id: needsDepartment ? Number(departmentValue) : null, district_id: f.district_id ? Number(f.district_id) : null } });
      setIssued({ title: "Activation link", email: r.user.email, token: r.activation });
      setOk(`Account created for ${r.user.email}. It stays unable to sign in until you verify it.`);
      setF({ ...f, email: "", full_name: "" }); users.reload();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }
  async function patch(u: User, body: object, label: string) {
    setErr(null); setOk(null);
    try { await api(`/users/${u.id}`, { method: "PATCH", json: body }); setOk(`${label}: ${u.email}`); users.reload(); }
    catch (x) { setErr((x as Error).message); }
  }
  async function verify(e: React.FormEvent) {
    e.preventDefault(); if (!verifying) return; setErr(null); setOk(null);
    try { await api(`/users/${verifying.id}/verify`, { method: "POST", json: { note: note.trim() } }); setOk(`Verified ${verifying.email}. They can now sign in.`); setVerifying(null); setNote(""); users.reload(); }
    catch (x) { setErr((x as Error).message); }
  }
  async function resetLink(u: User) {
    setErr(null); setOk(null); setIssued(null);
    try { const t = await api<IssuedToken>(`/users/${u.id}/reset-token`, { method: "POST" }); setIssued({ title: t.purpose === "activate" ? "Activation link" : "Password reset link", email: u.email, token: t }); }
    catch (x) { setErr((x as Error).message); }
  }

  return (
    <Shell title="Users" subtitle="Provision accounts, verify identities and manage access. Every action here is recorded in the audit log." perm="users">
      {err && <ErrorBox message={err} />}
      {ok && <Notice message={ok} />}
      {issued && <LinkBox {...issued} onClose={() => setIssued(null)} />}
      <Card title="Provision an account">
        <p className="mb-3 text-sm text-muted">No password is set here. The person receives a one-time link and chooses their own. You then record how you verified their identity and government employment; until then they cannot sign in.</p>
        <form onSubmit={create} className="grid gap-3 md:grid-cols-2">
          <Field label="Full name"><input className={inputCls} required maxLength={200} value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
          <Field label="Official email"><input className={inputCls} type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
          <Field label="Role"><select className={inputCls} value={f.role} onChange={(e) => setF({ ...f, role: e.target.value as Role })}>
            {roles.map((k) => <option key={k} value={k}>{ROLE_LABEL[k]}</option>)}</select></Field>
          <Field label="Department">
            <select className={inputCls} required={needsDepartment} disabled={!superAdmin || !needsDepartment} value={needsDepartment ? departmentValue : ""} onChange={(e) => setF({ ...f, department_id: e.target.value })}>
              {superAdmin && <option value="">{needsDepartment ? "Select a department" : "Not applicable"}</option>}
              {departments.data?.filter((d) => superAdmin || d.id === me?.department_id).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
          <Field label="District scope"><select className={inputCls} value={f.district_id} onChange={(e) => setF({ ...f, district_id: e.target.value })}>
            <option value="">State-level (all districts)</option>{districts.data?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
          <p className="self-end text-xs text-muted">{ROLE_HELP[f.role]}</p>
          <div className="md:col-span-2"><Button type="submit" disabled={busy}>{busy ? "Creating…" : "Create account and get link"}</Button></div>
        </form>
      </Card>
      {verifying && (
        <Card title={`Verify ${verifying.full_name}`}>
          <form onSubmit={verify} className="space-y-3">
            <p className="text-sm text-muted">Confirm that you have checked that <strong>{verifying.email}</strong> belongs to a real government employee of this department (for example against the staff roster or by calling the department). Your note is stored in the audit log.</p>
            <Field label="How did you verify this person?"><textarea className={inputCls} required minLength={5} maxLength={500} rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
            <div className="flex gap-2"><Button type="submit" disabled={note.trim().length < 5}>Record verification</Button><Button type="button" variant="ghost" onClick={() => setVerifying(null)}>Cancel</Button></div>
          </form>
        </Card>
      )}
      <Card title="Accounts">
        {users.error && <ErrorBox message={users.error} onRetry={users.reload} />}
        {users.loading ? <Spinner /> : users.data && users.data.length === 0 ? <Empty>No accounts in your scope yet.</Empty> : (
          <Table head={["Name", "Role", "Department", "District", "Status", "Last sign-in", <span key="a" className="sr-only">Actions</span>]}>
            {users.data?.map((u) => {
              const self = u.id === me?.id;
              const editable = superAdmin || DEPARTMENT_ASSIGNABLE.includes(u.role);
              return (
                <tr key={u.id}>
                  <td><span className="font-medium">{u.full_name}</span><br /><span className="text-xs text-muted">{u.email}</span></td>
                  <td>{self || !editable ? ROLE_LABEL[u.role] : (
                    <select aria-label={`Role for ${u.email}`} className={inputCls} style={{ minWidth: "11.5rem" }} value={u.role} onChange={(e) => patch(u, { role: e.target.value }, "Role updated")}>
                      {roles.map((k) => <option key={k} value={k}>{ROLE_LABEL[k]}</option>)}</select>)}</td>
                  <td>{depName(u.department_id)}</td><td>{dname(u.district_id)}</td>
                  <td><Badge tone={STATUS[u.status].tone}>{STATUS[u.status].label}</Badge></td>
                  <td className="text-xs text-muted">{u.last_login_at ? fmtDate(u.last_login_at) : "Never"}</td>
                  <td className="whitespace-nowrap text-right">{!self && (
                    <>
                      {u.status === "pending_verification" && <Button variant="secondary" onClick={() => { setVerifying(u); setNote(""); }}>Verify</Button>}
                      <Button variant="ghost" onClick={() => resetLink(u)}>{u.last_login_at || u.verified_at ? "Reset link" : "New link"}</Button>
                      <Button variant="ghost" onClick={() => patch(u, { is_active: !u.is_active }, u.is_active ? "Suspended" : "Reactivated")}>{u.is_active ? "Suspend" : "Reactivate"}</Button>
                    </>
                  )}</td>
                </tr>
              );
            })}
          </Table>
        )}
      </Card>
      <Departments />
    </Shell>
  );
}

function Departments() {
  const { user: me } = useAuth();
  const departments = useLoad(() => api<Department[]>("/departments"));
  const [edit, setEdit] = useState<{ id: number; name: string } | null>(null);
  const [create, setCreate] = useState({ code: "", name: "" });
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const superAdmin = can(me, "system.admin");
  if (!can(me, "department.settings")) return null;
  const mine = (d: Department) => superAdmin || d.id === me?.department_id;

  async function save(e: React.FormEvent) {
    e.preventDefault(); if (!edit) return; setErr(null); setOk(null);
    try { await api(`/departments/${edit.id}`, { method: "PATCH", json: { name: edit.name.trim() } }); setOk("Department updated."); setEdit(null); departments.reload(); }
    catch (x) { setErr((x as Error).message); }
  }
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setOk(null);
    try { await api("/departments", { method: "POST", json: { code: create.code.trim(), name: create.name.trim() } }); setOk("Department added."); setCreate({ code: "", name: "" }); departments.reload(); }
    catch (x) { setErr((x as Error).message); }
  }
  return (
    <Card title="Departments">
      {err && <ErrorBox message={err} />}
      {ok && <Notice message={ok} />}
      {departments.loading ? <Spinner /> : (
        <Table head={["Code", "Name", <span key="a" className="sr-only">Actions</span>]}>
          {departments.data?.filter(mine).map((d) => (
            <tr key={d.id}>
              <td className="font-mono text-xs">{d.code}</td>
              <td>{edit?.id === d.id ? (
                <form onSubmit={save} className="flex gap-2"><input aria-label="Department name" className={inputCls} required minLength={2} value={edit.name} onChange={(e) => setEdit({ id: d.id, name: e.target.value })} />
                  <Button type="submit">Save</Button><Button type="button" variant="ghost" onClick={() => setEdit(null)}>Cancel</Button></form>
              ) : d.name}</td>
              <td className="text-right">{edit?.id !== d.id && <Button variant="ghost" onClick={() => setEdit({ id: d.id, name: d.name })}>Rename</Button>}</td>
            </tr>
          ))}
        </Table>
      )}
      {superAdmin && (
        <form onSubmit={add} className="mt-4 grid gap-3 border-t border-line pt-4 md:grid-cols-[8rem_1fr_auto]">
          <Field label="Code"><input className={inputCls} required minLength={2} maxLength={16} value={create.code} onChange={(e) => setCreate({ ...create, code: e.target.value })} /></Field>
          <Field label="New department name"><input className={inputCls} required minLength={2} value={create.name} onChange={(e) => setCreate({ ...create, name: e.target.value })} /></Field>
          <div className="flex items-end"><Button type="submit">Add department</Button></div>
        </form>
      )}
    </Card>
  );
}
