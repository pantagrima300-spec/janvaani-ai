"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { Button, ErrorBox, Field, Notice, inputCls } from "@/components/ui";

export default function LoginPage() {
  const { user, login, expired } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (user) router.replace("/"); }, [user, router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try { await login(email.trim(), password); router.replace("/"); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-navy via-navy-dark to-navy p-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-2xl border border-line bg-white p-8 shadow-xl">
        <div className="flex items-center gap-3 border-b-4 border-saffron pb-4">
          <span aria-hidden className="grid h-11 w-11 place-items-center rounded-xl bg-navy text-xl font-bold text-white">J</span>
          <div>
            <h1 className="text-2xl font-bold leading-tight text-navy">JanVaani AI</h1>
            <p className="text-xs text-muted">Information & Public Relations Department, Uttarakhand</p>
          </div>
        </div>
        {expired && !error && <Notice message="Your session has ended. Please sign in again." />}
        {error && <ErrorBox message={error} />}
        <Field label="Email"><input className={inputCls} type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        <Field label="Password"><input className={inputCls} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <Button type="submit" disabled={busy} className="w-full">{busy ? "Signing in…" : "Sign in"}</Button>
        <p className="text-xs text-muted">
          Forgot your password, or is this a new account? Ask your department administrator for a one-time link, then{" "}
          <Link href="/reset" className="font-medium text-navy underline">set your password</Link>.
        </p>
        <p className="text-xs text-muted">Authorised government users only. All actions are logged.</p>
      </form>
    </div>
  );
}
