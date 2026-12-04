"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import Shell from "@/components/Shell";
import { IssueStatusBadge, PriorityBadge, STATUS_LABELS } from "@/components/issues";
import { Badge, Button, Card, Empty, ErrorBox, Field, Provenance, Spinner, Table, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { Issue, Topic } from "@/lib/types";

export default function IssuesPage() {
  const router = useRouter();
  const [status, setStatus] = useState("");
  const issues = useLoad(() => api<Issue[]>(`/issues${status ? `?status=${status}` : ""}`), [status]);
  const topics = useLoad(() => api<Topic[]>("/intel/topics"));
  const [f, setF] = useState({ topic_id: "", title: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function create(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const i = await api<Issue>("/issues", { method: "POST", json: { title: f.title, topic_id: Number(f.topic_id) } });
      router.push(`/issues/${i.id}`);
    } catch (x) { setErr((x as Error).message); setBusy(false); }
  }

  return (
    <Shell title="Issues" subtitle="People-curated issues built from several public posts. The score only orders the queue; a person decides what happens next.">
      <Card title="Review queue" actions={
        <select aria-label="Filter by status" className={`${inputCls} w-auto`} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          {Object.entries(STATUS_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>}>
        {issues.error && <ErrorBox message={issues.error} onRetry={issues.reload} />}
        {issues.loading ? <Spinner /> : issues.data && issues.data.length === 0 ? (
          <Empty>No issues{status ? " with this status" : " yet"}. Create one from a topic below, once posts have been ingested and topics rebuilt.</Empty>
        ) : (
          <Table head={["Priority", "Issue", "District", "Department", "Posts", "Status"]}>
            {issues.data?.map((i) => (
              <tr key={i.id}>
                <td className="whitespace-nowrap"><PriorityBadge p={i.priority} /></td>
                <td><Link href={`/issues/${i.id}`} className="font-medium text-navy hover:underline">{i.title}</Link></td>
                <td>{i.district}</td>
                <td>{i.department ?? (i.suggested_department ? <span className="text-muted">{i.suggested_department} <Badge tone="warn">suggested</Badge></span> : <span className="text-muted">—</span>)}</td>
                <td className="tabular-nums">{i.post_count}</td>
                <td><IssueStatusBadge status={i.status} /></td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      <Card title="Create an issue from a topic" actions={<Provenance kind="ai" />}>
        <form onSubmit={create} className="grid gap-3 md:grid-cols-3">
          <Field label="Topic (cluster of similar posts)">
            <select className={inputCls} required value={f.topic_id} onChange={(e) => {
              const t = topics.data?.find((x) => String(x.id) === e.target.value);
              setF({ topic_id: e.target.value, title: f.title || (t ? t.label : "") });
            }}>
              <option value="">Choose a topic…</option>
              {topics.data?.map((t) => <option key={t.id} value={t.id}>{t.label} ({t.size} posts)</option>)}
            </select>
          </Field>
          <Field label="Issue title (edit to describe the problem)">
            <input className={inputCls} required minLength={5} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
          </Field>
          <div className="flex items-end"><Button type="submit" disabled={busy || !f.topic_id}>{busy ? "Creating…" : "Create issue"}</Button></div>
          {err && <div className="md:col-span-3"><ErrorBox message={err} /></div>}
        </form>
        <p className="mt-2 text-xs text-muted">Topics are automatic clusters and may be wrong. Check the evidence posts on the issue page before acting.</p>
      </Card>
    </Shell>
  );
}
