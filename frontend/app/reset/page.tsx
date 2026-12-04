"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Button, ErrorBox, Field, Notice, inputCls } from "@/components/ui";

/** The one-time token travels in the URL fragment (#token=...), which browsers never send to servers or proxies. */
export default function ResetPage() {
  const [token, setToken] = useState("");
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const fromLink = new URLSearchParams(window.location.hash.slice(1)).get("token");
    if (fromLink) { setToken(fromLink); window.history.replaceState(null, "", window.location.pathname); }
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (pw !== again) { setError("The two passwords do not match."); return; }
    setBusy(true); setError(null);
    try { await api("/auth/set-password", { method: "POST", json: { token: token.trim(), new_password: pw } }); setDone(true); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-navy via-navy-dark to-navy p-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-2xl border border-line bg-white p-8 shadow-xl">
        <div className="border-b-4 border-saffron pb-4">
          <h1 className="text-xl font-bold text-navy">Set your password</h1>
          <p className="mt-1 text-xs text-muted">Use the one-time link your administrator gave you. It works once and expires.</p>
        </div>
        {done ? (
          <>
            <Notice message="Password saved. If this is a new account, an administrator must verify it before you can sign in." />
            <Link href="/login" className="block text-center text-sm font-medium text-navy underline">Go to sign in</Link>
          </>
        ) : (
          <>
            {error && <ErrorBox message={error} />}
            {!token && <Field label="One-time token"><input className={inputCls} required value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" /></Field>}
            <Field label="New password (10+ characters)"><input className={inputCls} type="password" autoComplete="new-password" minLength={10} required value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
            <Field label="Repeat new password"><input className={inputCls} type="password" autoComplete="new-password" minLength={10} required value={again} onChange={(e) => setAgain(e.target.value)} /></Field>
            <p className="text-xs text-muted">Not digits-only, not a common password, and it must not contain your email name.</p>
            <Button type="submit" disabled={busy} className="w-full">{busy ? "Saving…" : "Save password"}</Button>
          </>
        )}
      </form>
    </div>
  );
}
