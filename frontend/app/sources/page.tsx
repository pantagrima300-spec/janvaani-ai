"use client";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, Spinner, fmtDate, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { District, IngestResult, Source } from "@/lib/types";

export default function SourcesPage() {
  const sources = useLoad(() => api<Source[]>("/intel/sources"));
  const districts = useLoad(() => api<District[]>("/districts"));
  const [f, setF] = useState({ name: "", url: "", district_id: "" });
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | "new" | null>(null);

  async function create(e: React.FormEvent) {
    e.preventDefault(); setBusy("new"); setErr(null); setOk(null);
    try {
      await api("/intel/sources", { method: "POST", json: { ...f, district_id: f.district_id ? Number(f.district_id) : null } });
      setOk(`Added ${f.name}`); setF({ name: "", url: "", district_id: "" }); sources.reload();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(null); }
  }
  async function ingest(s: Source) {
    setBusy(s.id); setErr(null); setOk(null);
    try {
      const r = await api<IngestResult>(`/intel/sources/${s.id}/ingest`, { method: "POST" });
      r.error ? setErr(`${s.name}: ${r.error}`) : setOk(`${s.name}: ${r.new} new of ${r.fetched} items`);
      sources.reload();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(null); }
  }
  async function toggle(s: Source) {
    setErr(null); setOk(null);
    try { await api(`/intel/sources/${s.id}`, { method: "PATCH", json: { is_active: !s.is_active } }); sources.reload(); }
    catch (x) { setErr((x as Error).message); }
  }

  return (
    <Shell title="Sources" subtitle="Feeds the system reads. Posts from here are public signals, not official statements." perm="system.admin">
      {err && <ErrorBox message={err} />}
      {ok && <Notice message={ok} />}
      <Card title="Add an RSS / Atom feed">
        <form onSubmit={create} className="grid gap-3 md:grid-cols-3">
          <Field label="Name"><input className={inputCls} required minLength={2} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Feed URL (http/https, public addresses only)"><input className={inputCls} type="url" required value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} /></Field>
          <Field label="District"><select className={inputCls} value={f.district_id} onChange={(e) => setF({ ...f, district_id: e.target.value })}>
            <option value="">State-wide</option>{districts.data?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
          <div className="md:col-span-3"><Button type="submit" disabled={busy === "new"}>{busy === "new" ? "Adding…" : "Add feed"}</Button>
            <span className="ml-3 text-xs text-muted">Only RSS/Atom is supported. X, Reddit, WhatsApp and web scraping are not implemented.</span></div>
        </form>
      </Card>
      <Card title="Configured feeds">
        {sources.error && <ErrorBox message={sources.error} onRetry={sources.reload} />}
        {sources.loading ? <Spinner /> : sources.data && sources.data.length === 0 ? <Empty>No feeds configured.</Empty> : (
          <ul className="divide-y divide-line text-sm">
            {sources.data?.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="font-medium">{s.name} {!s.is_active && <Badge>Paused</Badge>} {s.last_status === "error" && <Badge tone="bad">Last fetch failed</Badge>}</p>
                  <p className="truncate text-xs text-muted">{s.url}</p>
                  <p className={`text-xs ${s.last_status === "error" ? "text-neg" : "text-muted"}`}>
                    {s.last_fetched_at ? `Last fetch ${fmtDate(s.last_fetched_at)}: ${s.last_status}${s.last_error ? ` — ${s.last_error}` : ""}` : "Never fetched"}</p>
                </div>
                <div className="flex gap-2">
                  <Button variant="secondary" disabled={busy === s.id} onClick={() => ingest(s)}>{busy === s.id ? "Fetching…" : "Fetch now"}</Button>
                  <Button variant="ghost" onClick={() => toggle(s)}>{s.is_active ? "Pause" : "Resume"}</Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </Shell>
  );
}
