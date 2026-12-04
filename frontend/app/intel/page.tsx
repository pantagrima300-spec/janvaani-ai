"use client";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Badge, Button, Card, Empty, ErrorBox, Notice, Provenance, Spinner, fmtDate, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Alert, District, IngestResult, Post, Related, Summary, Topic } from "@/lib/types";
import { can } from "@/lib/workflow";

const SENT: Record<string, "bad" | "neutral" | "good"> = { negative: "bad", neutral: "neutral", positive: "good" };
const ALERT_TEXT: Record<Alert["kind"], string> = {
  emerging: "New activity with no earlier baseline", volume_spike: "Volume well above the recent baseline", negativity: "Share of negative posts rising",
};
const LANG: Record<string, string> = { en: "English", hi: "Devanagari (Hindi/Garhwali/Kumaoni)", mixed: "Mixed", und: "Undetermined" };

function PostRow({ p }: { p: Post }) {
  const [rel, setRel] = useState<Related | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function check() {
    setBusy(true); setErr(null);
    try { setRel(await api<Related>(`/intel/posts/${p.id}/related-sources`)); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <li className="py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        {p.url ? <a href={p.url} target="_blank" rel="noopener noreferrer" className="font-medium text-navy hover:underline">{p.title}</a> : <span className="font-medium">{p.title}</span>}
        <Badge tone={SENT[p.sentiment]}>{p.sentiment}</Badge>
        <span className="text-xs text-muted">{p.language} · {fmtDate(p.published_at ?? p.fetched_at)}</span>
        <Button variant="ghost" className="ml-auto !px-2 !py-1 text-xs" disabled={busy} onClick={check}>{busy ? "Checking…" : "Check official sources"}</Button>
      </div>
      {p.text && <p className="mt-1 line-clamp-2 text-muted">{p.text}</p>}
      {err && <div className="mt-2"><ErrorBox message={err} /></div>}
      {rel && (
        <div className="mt-2 rounded-lg border border-line bg-paper p-3">
          <div className="mb-1 flex items-center gap-2"><Provenance kind="official" /><p className="text-xs text-muted">{rel.note}</p></div>
          {rel.sources.length === 0 ? <p className="text-xs">No official documents indexed.</p> : rel.sources.map((s) => (
            <p key={s.document_id + s.text.slice(0, 10)} className={`mt-1 text-xs ${s.above_threshold ? "" : "opacity-50"}`}>
              <strong>{s.title}</strong> (match {s.score}{!s.above_threshold && ", below threshold"}): {s.text.slice(0, 200)}
            </p>
          ))}
        </div>
      )}
    </li>
  );
}

export default function Intel() {
  const { user } = useAuth();
  const [f, setF] = useState({ sentiment: "", language: "", topic_id: "", q: "" });
  const [applied, setApplied] = useState(f);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const summary = useLoad(() => api<Summary>("/intel/summary"));
  const alerts = useLoad(() => api<Alert[]>("/intel/alerts"));
  const topics = useLoad(() => api<Topic[]>("/intel/topics"));
  const districts = useLoad(() => api<District[]>("/districts"));
  const dname = (id: number) => districts.data?.find((d) => d.id === id)?.name ?? `District ${id}`;
  const qs = new URLSearchParams(Object.entries(applied).filter(([, v]) => v) as [string, string][]).toString();
  const posts = useLoad(() => api<Post[]>(`/intel/posts?limit=50${qs ? `&${qs}` : ""}`), [qs]);
  const reloadAll = () => { summary.reload(); alerts.reload(); topics.reload(); posts.reload(); };

  async function run(label: string, fn: () => Promise<string>) {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(`${label}: ${await fn()}`); reloadAll(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const ingest = () => run("Ingestion", async () => {
    const r = await api<IngestResult[]>("/intel/ingest-all", { method: "POST" });
    const errs = r.filter((x) => x.error);
    return `${r.reduce((a, x) => a + x.new, 0)} new posts from ${r.length} sources${errs.length ? `; ${errs.length} failed (${errs[0].error})` : ""}`;
  });
  const rebuild = () => run("Topics", async () => {
    const r = await api<{ topics: number; posts_clustered: number; posts_considered: number; embedder: string }>("/intel/topics/rebuild", { method: "POST" });
    return `${r.topics} topics, ${r.posts_clustered} of ${r.posts_considered} posts clustered (embedder ${r.embedder})`;
  });
  const canRun = can(user, "operations.run");
  const sentTotal = summary.data ? Object.values(summary.data.by_sentiment).reduce((a, b) => a + b, 0) : 0;

  return (
    <Shell title="Intelligence" subtitle="Public signals from configured feeds, analysed automatically. Indicative only; verify before acting.">
      {err && <ErrorBox message={err} />}
      {msg && <Notice message={msg} />}
      <div role="note" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
        Sentiment is a keyword-lexicon baseline (not a trained model) and language detection is script-based; Hindi, Garhwali and
        Kumaoni cannot yet be told apart. Treat results as indicative and verify before acting.
      </div>
      {canRun && (
        <div className="flex flex-wrap gap-2">
          <Button disabled={busy} onClick={ingest}>{busy ? "Working…" : "Fetch new posts from all sources"}</Button>
          {user?.district_id == null && <Button variant="secondary" disabled={busy} onClick={rebuild}>Rebuild topics</Button>}
        </div>
      )}

      <Card title={`Last ${summary.data?.days ?? 7} days`} actions={<Provenance kind="signal" />}>
        {summary.loading ? <Spinner /> : summary.error ? <ErrorBox message={summary.error} onRetry={summary.reload} /> : summary.data && (
          summary.data.posts === 0 ? <Empty>No posts yet. A Super Administrator adds feeds on the Sources page, then run ingestion.</Empty> : (
            <div className="space-y-3 text-sm">
              <p><strong className="text-2xl text-navy">{summary.data.posts}</strong> posts</p>
              <div className="flex h-3 overflow-hidden rounded-full bg-paper" role="img" aria-label="Sentiment split">
                {(["negative", "neutral", "positive"] as const).map((k) => (
                  <div key={k} style={{ width: `${((summary.data!.by_sentiment[k] ?? 0) / sentTotal) * 100}%` }}
                    className={k === "negative" ? "bg-neg" : k === "positive" ? "bg-pos" : "bg-neu"} />
                ))}
              </div>
              <p className="text-muted">{(["negative", "neutral", "positive"] as const).map((k) => `${k}: ${summary.data!.by_sentiment[k] ?? 0}`).join(" · ")}
                {" | "}{Object.entries(summary.data.by_language).map(([k, v]) => `${k}: ${v}`).join(" · ")}</p>
            </div>
          ))}
      </Card>

      <Card title="Alerts" actions={<Provenance kind="ai" />}>
        {alerts.error && <ErrorBox message={alerts.error} onRetry={alerts.reload} />}
        {alerts.loading ? <Spinner /> : alerts.data && alerts.data.length === 0 ? <Empty>No unusual activity detected in the last 24 hours.</Empty> : (
          <ul className="divide-y divide-line text-sm">
            {alerts.data?.map((a, i) => (
              <li key={i} className="py-2">
                <span className="mr-2"><Badge tone="bad">{a.kind.replace("_", " ")}</Badge></span>
                <strong>{a.topic_label ?? "All topics"}</strong>{a.district_id && <span className="text-muted"> · {dname(a.district_id)}</span>}
                <p className="text-xs text-muted">{ALERT_TEXT[a.kind]}: {a.recent_posts} posts in 24h (baseline {a.baseline_posts}), {Math.round(a.recent_negative_share * 100)}% negative.</p>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Topics" actions={<Provenance kind="ai" />}>
        {topics.error && <ErrorBox message={topics.error} onRetry={topics.reload} />}
        {topics.loading ? <Spinner /> : topics.data && topics.data.length === 0 ? <Empty>No topics yet. Topics appear after posts are ingested and topics are rebuilt.</Empty> : (
          <div className="flex flex-wrap gap-2">
            {topics.data?.map((t) => (
              <button key={t.id} onClick={() => { const n = { ...f, topic_id: String(t.id) }; setF(n); setApplied(n); }}
                className="rounded-full border border-line bg-white px-3 py-1 text-sm hover:border-navy" title={t.keywords.join(", ")}>
                {t.label} <span className="text-muted">({t.size})</span>
              </button>
            ))}
          </div>
        )}
      </Card>

      <Card title="Posts" actions={<Provenance kind="signal" />}>
        <form className="mb-3 grid gap-2 md:grid-cols-5" onSubmit={(e) => { e.preventDefault(); setApplied(f); }}>
          <input aria-label="Search posts" className={`${inputCls} md:col-span-2`} placeholder="Search text…" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
          <select aria-label="Sentiment" className={inputCls} value={f.sentiment} onChange={(e) => setF({ ...f, sentiment: e.target.value })}>
            <option value="">Any sentiment</option><option value="negative">Negative</option><option value="neutral">Neutral</option><option value="positive">Positive</option></select>
          <select aria-label="Language" className={inputCls} value={f.language} onChange={(e) => setF({ ...f, language: e.target.value })}>
            <option value="">Any language</option>{Object.entries(LANG).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <div className="flex gap-2"><Button type="submit" variant="secondary">Filter</Button>
            {(applied.topic_id || applied.q || applied.sentiment || applied.language) && <Button type="button" variant="ghost" onClick={() => { const c = { sentiment: "", language: "", topic_id: "", q: "" }; setF(c); setApplied(c); }}>Clear</Button>}</div>
        </form>
        {posts.error && <ErrorBox message={posts.error} onRetry={posts.reload} />}
        {posts.loading ? <Spinner /> : posts.data && posts.data.length === 0 ? <Empty>No posts match.</Empty> : (
          <ul className="divide-y divide-line">{posts.data?.map((p) => <PostRow key={p.id} p={p} />)}</ul>
        )}
      </Card>
    </Shell>
  );
}
