"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Badge, Button, Card, ErrorBox, Field, Notice, fmtDate, inputCls, useLoad } from "@/components/ui";
import { api, setToken } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Department } from "@/lib/types";
import { ROLE_HELP, ROLE_LABEL } from "@/lib/workflow";

export default function ProfilePage() {
  const { user, refresh, logout } = useAuth();
  const router = useRouter();
  const departments = useLoad(() => api<Department[]>("/departments"));
  const [name, setName] = useState<string | null>(null);
  const [pw, setPw] = useState({ current: "", next: "", again: "" });
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!user) return <Shell title="My account"><span /></Shell>;
  const dept = departments.data?.find((d) => d.id === user.department_id)?.name;
  const shownName = name ?? user.full_name;

  async function saveName(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setOk(null); setBusy(true);
    try { await api("/auth/me", { method: "PATCH", json: { full_name: shownName } }); await refresh(); setName(null); setOk("Profile updated."); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }
  async function changePassword(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setOk(null);
    if (pw.next !== pw.again) { setErr("The new passwords do not match."); return; }
    setBusy(true);
    try {
      const r = await api<{ access_token: string }>("/auth/change-password", { method: "POST", json: { current_password: pw.current, new_password: pw.next } });
      setToken(r.access_token); setPw({ current: "", next: "", again: "" }); setOk("Password changed. Your other sessions were signed out.");
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }

  return (
    <Shell title="My account" subtitle="Your profile, role and password.">
      {err && <ErrorBox message={err} />}
      {ok && <Notice message={ok} />}
      <Card title="Profile">
        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          <div><dt className="text-muted">Email</dt><dd className="font-medium">{user.email}</dd></div>
          <div><dt className="text-muted">Role</dt><dd><Badge tone="info">{ROLE_LABEL[user.role]}</Badge> <span className="text-xs text-muted">{ROLE_HELP[user.role]}</span></dd></div>
          <div><dt className="text-muted">Department</dt><dd className="font-medium">{dept ?? (user.department_id ? `#${user.department_id}` : "All departments")}</dd></div>
          <div><dt className="text-muted">Last sign-in</dt><dd className="font-medium">{user.last_login_at ? fmtDate(user.last_login_at) : "This is your first session"}</dd></div>
        </dl>
        <form onSubmit={saveName} className="mt-4 flex flex-wrap items-end gap-3 border-t border-line pt-4">
          <div className="min-w-60 flex-1"><Field label="Full name"><input className={inputCls} required maxLength={200} value={shownName} onChange={(e) => setName(e.target.value)} /></Field></div>
          <Button type="submit" disabled={busy || shownName.trim() === user.full_name}>Save name</Button>
        </form>
      </Card>
      <Card title="Change password">
        <form onSubmit={changePassword} className="grid gap-3 md:grid-cols-3">
          <Field label="Current password"><input className={inputCls} type="password" autoComplete="current-password" required value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></Field>
          <Field label="New password (10+ characters)"><input className={inputCls} type="password" autoComplete="new-password" minLength={10} required value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} /></Field>
          <Field label="Repeat new password"><input className={inputCls} type="password" autoComplete="new-password" minLength={10} required value={pw.again} onChange={(e) => setPw({ ...pw, again: e.target.value })} /></Field>
          <div className="md:col-span-3"><Button type="submit" disabled={busy}>Change password</Button></div>
        </form>
      </Card>
      <Card title="Sign out everywhere">
        <p className="mb-3 text-sm text-muted">Signing out ends every session of your account on every device.</p>
        <Button variant="secondary" onClick={async () => { await logout(); router.replace("/login"); }}>Sign out</Button>
      </Card>
    </Shell>
  );
}
