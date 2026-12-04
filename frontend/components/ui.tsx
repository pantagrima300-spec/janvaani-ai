"use client";
import { useCallback, useEffect, useState } from "react";
import type { DraftStatus } from "@/lib/types";
import { STATUS_LABEL } from "@/lib/workflow";

export function Button({ variant = "primary", className = "", ...p }:
  React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" | "ghost" }) {
  const styles = {
    primary: "bg-navy text-white hover:bg-navy-dark",
    secondary: "bg-white text-navy border border-line hover:bg-paper",
    danger: "bg-red-700 text-white hover:bg-red-800",
    ghost: "text-navy hover:bg-paper",
  }[variant];
  return <button {...p} className={`inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50 ${styles} ${className}`} />;
}

export function Card({ title, children, actions, className = "" }:
  { title?: string; children: React.ReactNode; actions?: React.ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-line bg-white p-5 shadow-sm ${className}`}>
      {(title || actions) && (
        <div className="mb-3 flex items-center justify-between gap-3">
          {title && <h2 className="text-base font-semibold text-navy">{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export const Spinner = ({ label = "Loading…" }: { label?: string }) => (
  <div role="status" className="flex items-center gap-2 py-6 text-sm text-muted">
    <span className="h-4 w-4 animate-spin rounded-full border-2 border-navy border-t-transparent" />{label}
  </div>
);

export const ErrorBox = ({ message, onRetry }: { message: string; onRetry?: () => void }) => (
  <div role="alert" className="flex items-start justify-between gap-3 rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800">
    <span>{message}</span>
    {onRetry && <button onClick={onRetry} className="font-medium underline">Retry</button>}
  </div>
);

export const Notice = ({ message }: { message: string }) => (
  <div role="status" className="rounded-lg border border-green-300 bg-green-50 p-3 text-sm text-green-800">{message}</div>
);

export const Empty = ({ children }: { children: React.ReactNode }) => (
  <p className="rounded-lg border border-dashed border-line py-8 text-center text-sm text-muted">{children}</p>
);

const BADGE: Record<DraftStatus, string> = {
  draft: "bg-slate-100 text-slate-700", pending_review: "bg-amber-100 text-amber-800",
  pending_approval: "bg-blue-100 text-blue-800", approved: "bg-green-100 text-green-800", published: "bg-emerald-200 text-emerald-900",
};
export const StatusBadge = ({ status }: { status: DraftStatus }) => (
  <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${BADGE[status]}`}>{STATUS_LABEL[status]}</span>
);

type Tone = "neutral" | "info" | "good" | "warn" | "bad";
const TONE: Record<Tone, string> = {
  neutral: "bg-slate-100 text-slate-700", info: "bg-blue-100 text-blue-800", good: "bg-green-100 text-green-800",
  warn: "bg-amber-100 text-amber-900", bad: "bg-red-100 text-red-800",
};
export const Badge = ({ tone = "neutral", children }: { tone?: Tone; children: React.ReactNode }) => (
  <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${TONE[tone]}`}>{children}</span>
);

/** One headline number with context. `hint` explains where the number comes from or its caveat. */
export function StatCard({ label, value, hint, href, tone }:
  { label: string; value: React.ReactNode; hint?: string; href?: string; tone?: "bad" }) {
  const body = (
    <>
      <p className="text-sm font-medium text-muted">{label}</p>
      <p className={`mt-1 text-3xl font-bold tabular-nums ${tone === "bad" ? "text-neg" : "text-navy"}`}>{value}</p>
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
    </>
  );
  const cls = "block rounded-xl border border-line bg-white p-4 shadow-sm";
  return href ? <a href={href} className={`${cls} transition hover:border-navy hover:shadow`}>{body}</a> : <div className={cls}>{body}</div>;
}

/** Provenance label so official records, public signals and AI output are never visually confused. */
export function Provenance({ kind }: { kind: "official" | "signal" | "ai" }) {
  const m = {
    official: ["Official record", "info"], signal: ["Public signal", "neutral"], ai: ["AI interpretation", "warn"],
  } as const;
  return <Badge tone={m[kind][1]}>{m[kind][0]}</Badge>;
}

export const Field =({ label, children }: { label: string; children: React.ReactNode }) => (
  <label className="block text-sm">
    <span className="mb-1 block font-medium text-slate-700">{label}</span>
    {children}
  </label>
);
export const inputCls = "w-full rounded-lg border border-line bg-white px-3 py-2 text-sm placeholder:text-muted/70 hover:border-slate-400 disabled:bg-paper disabled:text-muted";

/** Shared table look: horizontal scroll on small screens, quiet header, zebra-free rows with hover. */
export function Table({ head, children, dense }: { head: React.ReactNode[]; children: React.ReactNode; dense?: boolean }) {
  return (
    <div className="relative overflow-x-auto">
      <table className={`w-full text-left ${dense ? "text-xs" : "text-sm"}`}>
        <thead className="border-b border-line text-xs font-semibold uppercase tracking-wide text-muted">
          <tr>{head.map((h, i) => <th key={i} scope="col" className="py-2 pr-3 font-semibold">{h}</th>)}</tr>
        </thead>
        <tbody className="[&>tr]:border-b [&>tr]:border-line [&>tr:last-child]:border-0 [&>tr:hover]:bg-paper/60 [&>tr>td]:py-2.5 [&>tr>td]:pr-3 [&>tr>td]:align-top">{children}</tbody>
      </table>
    </div>
  );
}

/** Loads data on mount / when deps change, exposing loading + error + reload. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(() => {
    setLoading(true); setError(null);
    fn().then(setData).catch((e: Error) => setError(e.message)).finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(run, [run]);
  return { data, error, loading, reload: run };
}

export const fmtDate = (s: string) => new Date(s).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
