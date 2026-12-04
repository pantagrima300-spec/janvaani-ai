"use client";
import Link from "next/link";
import Shell from "@/components/Shell";
import { DistrictChart, TrendChart } from "@/components/charts";
import { Badge, Card, Empty, ErrorBox, Provenance, Spinner, StatCard, StatusBadge, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Alert, Draft, DraftStatus, District, KbStatus, Summary, Topic, Trend } from "@/lib/types";
import { FORMAT_LABEL, STATUS_LABEL, can } from "@/lib/workflow";

const ORDER: DraftStatus[] = ["draft", "pending_review", "pending_approval", "approved", "published"];
const ALERT_LABEL: Record<Alert["kind"], string> = { emerging: "Emerging", volume_spike: "Volume spike", negativity: "Rising negativity" };

export default function Dashboard() {
  const { user } = useAuth();
  const drafts = useLoad(() => api<Draft[]>("/drafts?limit=200"));
  const kb = useLoad(() => api<KbStatus>("/knowledge/status"));
  const summary = useLoad(() => api<Summary>("/intel/summary?days=7"));
  const trend = useLoad(() => api<Trend>("/intel/trend?days=14"));
  const alerts = useLoad(() => api<Alert[]>("/intel/alerts"));
  const topics = useLoad(() => api<Topic[]>("/intel/topics"));
  const districts = useLoad(() => api<District[]>("/districts"));

  const dname = (id: number | null) => (id == null ? "State-wide" : districts.data?.find((d) => d.id === id)?.name ?? `District ${id}`);
  const list = drafts.data ?? [];
  const count = (s: DraftStatus) => list.filter((d) => d.status === s).length;
  const mine: Draft[] = !user ? [] : list.filter((d) =>
    (d.status === "pending_review" && can(user, "draft.review") && d.created_by !== user.id) ||
    (d.status === "pending_approval" && can(user, "draft.approve") && d.created_by !== user.id && d.reviewed_by !== user.id) ||
    (d.status === "draft" && d.created_by === user.id));

  const s = summary.data;
  const negShare = s && s.posts > 0 ? Math.round(((s.by_sentiment.negative ?? 0) / s.posts) * 100) : null;
  const noPosts = !!s && s.posts === 0;

  return (
    <Shell title="Executive dashboard" subtitle="Live counts from this system's own database. Nothing on this page is sample data.">
      {kb.data && !kb.data.semantic && (
        <div role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <strong>Search quality warning:</strong> the knowledge base is using a basic keyword matcher ({kb.data.embedder}), not a semantic
          model. Install the BGE-M3 model on the server for reliable retrieval.
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Public posts (7 days)" value={summary.loading ? "…" : s?.posts ?? "–"} href="/intel"
          hint="From configured RSS/Atom sources" />
        <StatCard label="Negative share" value={negShare == null ? "–" : `${negShare}%`} tone={negShare != null && negShare >= 40 ? "bad" : undefined}
          hint="Lexicon-based, not validated; use as a rough signal" />
        <StatCard label="Active alerts" value={alerts.loading ? "…" : alerts.data?.length ?? "–"} href="/intel" tone={(alerts.data?.length ?? 0) > 0 ? "bad" : undefined}
          hint="Rule-based, last 24 hours" />
        <StatCard label="Awaiting your action" value={drafts.loading ? "…" : mine.length} href="/drafts" hint="Drafts needing you now" />
      </div>

      <div className="grid gap-5 lg:grid-cols-5">
        <Card className="lg:col-span-3" title="Sentiment, last 14 days" actions={<Provenance kind="signal" />}>
          {trend.error ? <ErrorBox message={trend.error} onRetry={trend.reload} /> : trend.loading ? <Spinner /> :
            noPosts || (trend.data && trend.data.points.every((p) => p.negative + p.neutral + p.positive === 0))
              ? <Empty>No public posts in this period. A Super Administrator adds feeds on the Sources page; then ingestion populates this chart.</Empty>
              : trend.data && <TrendChart points={trend.data.points} />}
          <p className="mt-2 text-xs text-muted">Days are IST. Sentiment is a keyword-lexicon estimate (<code>lexicon-v1</code>), not a validated model.</p>
        </Card>
        <Card className="lg:col-span-2" title="By district, last 7 days" actions={<Provenance kind="signal" />}>
          {summary.error ? <ErrorBox message={summary.error} onRetry={summary.reload} /> : summary.loading ? <Spinner /> :
            !s || s.by_district.length === 0 ? <Empty>No posts to break down yet.</Empty> : <DistrictChart rows={s.by_district} />}
          {s && s.by_district.some((r) => r.district_id == null) && (
            <p className="mt-2 text-xs text-muted">Districts come from the source&apos;s configured district, else from a district named in the text (rule-based, unvalidated). &ldquo;Not assigned&rdquo; = no district or several named; the system does not guess.</p>
          )}
        </Card>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Alerts" actions={<Provenance kind="ai" />}>
          {alerts.error ? <ErrorBox message={alerts.error} onRetry={alerts.reload} /> : alerts.loading ? <Spinner /> :
            !alerts.data || alerts.data.length === 0 ? <Empty>No unusual activity detected in the last 24 hours.</Empty> : (
              <ul className="divide-y divide-line">
                {alerts.data.slice(0, 6).map((a, i) => (
                  <li key={i} className="py-2 text-sm">
                    <Badge tone="bad">{ALERT_LABEL[a.kind]}</Badge>
                    <span className="ml-2 font-medium">{a.topic_label ?? dname(a.district_id)}</span>
                    <p className="mt-0.5 text-xs text-muted">{dname(a.district_id)} · {a.recent_posts} posts in 24 h (baseline {a.baseline_posts}) · {Math.round(a.recent_negative_share * 100)}% negative</p>
                  </li>
                ))}
              </ul>
            )}
          <p className="mt-2 text-xs text-muted">Alerts are heuristics for human review, not confirmed incidents.</p>
        </Card>
        <Card title="Largest topics" actions={<Provenance kind="ai" />}>
          {topics.error ? <ErrorBox message={topics.error} onRetry={topics.reload} /> : topics.loading ? <Spinner /> :
            !topics.data || topics.data.length === 0 ? <Empty>No topics yet. Topics are built from ingested posts on the Intelligence page.</Empty> : (
              <ul className="divide-y divide-line">
                {topics.data.slice(0, 6).map((t) => (
                  <li key={t.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                    <span><span className="font-medium">{t.label}</span> <span className="text-xs text-muted">· {dname(t.district_id)}</span></span>
                    <Badge>{t.size} posts</Badge>
                  </li>
                ))}
              </ul>
            )}
        </Card>
      </div>

      <Card title="Communication workflow" actions={<Provenance kind="official" />}>
        {drafts.error ? <ErrorBox message={drafts.error} onRetry={drafts.reload} /> : drafts.loading ? <Spinner /> : (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
              {ORDER.map((st) => (
                <Link key={st} href={`/drafts?status=${st}`} className="rounded-lg border border-line p-3 hover:border-navy">
                  <p className="text-2xl font-bold tabular-nums text-navy">{count(st)}</p>
                  <p className="text-xs text-muted">{STATUS_LABEL[st]}</p>
                </Link>
              ))}
            </div>
            <p className="mt-2 text-xs text-muted">Counts cover the 200 most recent drafts you can access. Every draft needs human approval before it is published.</p>
            <h3 className="mb-1 mt-4 text-sm font-semibold text-navy">Needs your action</h3>
            {mine.length === 0 ? <Empty>Nothing is waiting for you.</Empty> : (
              <ul className="divide-y divide-line">
                {mine.map((d) => (
                  <li key={d.id} className="flex items-center justify-between gap-3 py-2">
                    <Link href={`/drafts/${d.id}`} className="font-medium text-navy hover:underline">{d.title}</Link>
                    <span className="flex items-center gap-2 text-xs text-muted">{FORMAT_LABEL[d.format]} <StatusBadge status={d.status} /></span>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </Card>

      <Card title="Knowledge base" actions={<Provenance kind="official" />}>
        {kb.loading ? <Spinner /> : kb.error ? <ErrorBox message={kb.error} onRetry={kb.reload} /> : kb.data && (
          <p className="text-sm text-slate-700">
            {kb.data.documents} documents · {kb.data.chunks} indexed passages · embedder <code>{kb.data.embedder}</code> · LLM <code>{kb.data.llm_provider}</code>
            {kb.data.chunks_needing_reindex > 0 && <span className="ml-2 text-amber-700">({kb.data.chunks_needing_reindex} passages need re-indexing)</span>}
          </p>
        )}
      </Card>
    </Shell>
  );
}
