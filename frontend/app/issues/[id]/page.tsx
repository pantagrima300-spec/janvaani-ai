"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import Shell from "@/components/Shell";
import { IssueStatusBadge, PriorityBreakdown, STATUS_LABELS } from "@/components/issues";
import { Badge, Button, Card, ErrorBox, Field, Notice, Provenance, Spinner, fmtDate, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Department, IssueDetail, IssueStatus } from "@/lib/types";
import { can } from "@/lib/workflow";

const NEXT: Record<IssueStatus, IssueStatus[]> = {
  open: ["monitoring", "escalated", "resolved", "dismissed"], monitoring: ["open", "escalated", "resolved", "dismissed"],
  escalated: ["monitoring", "resolved"], resolved: ["open"], dismissed: ["open"],
};
const VERB: Record<IssueStatus, string> = { open: "Reopen / set open", monitoring: "Monitor", escalated: "Escalate", resolved: "Mark resolved", dismissed: "Dismiss" };
const SENT = { negative: "bad", neutral: "neutral", positive: "good" } as const;

export default function IssuePage() {
  const id = useParams<{ id: string }>().id;
  const { user } = useAuth();
  const { data: i, error, loading, reload } = useLoad(() => api<IssueDetail>(`/issues/${id}`), [id]);
  const depts = useLoad(() => api<Department[]>("/departments"));
  const [comment, setComment] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const officer = can(user, "operations.run");

  async function act(label: string, fn: () => Promise<unknown>) {
    setBusy(true); setErr(null); setOk(null);
    try { await fn(); setOk(label); setComment(""); reload(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  if (loading && !i) return <Shell title="Issue"><Spinner /></Shell>;
  if (error || !i) return <Shell title="Issue"><ErrorBox message={error ?? "Issue not found"} onRetry={reload} /></Shell>;

  return (
    <Shell title={i.title} subtitle={`${i.district} · ${i.post_count} posts from ${i.sources_count} feed(s)${i.origin_topic_label ? ` · from topic "${i.origin_topic_label}"` : ""}`}>
      {err && <ErrorBox message={err} />}
      {ok && <Notice message={`${ok} — done.`} />}
      <div className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <Card title="Status and ownership" actions={<IssueStatusBadge status={i.status} />}>
            <div className="space-y-3 text-sm">
              <div>
                <p className="font-medium">Department</p>
                {i.department ? <p>{i.department} <Badge tone="good">confirmed by a person</Badge></p> : i.suggested_department ? (
                  <p>{i.suggested_department} <Badge tone="warn">suggested, not confirmed</Badge>
                    <span className="block text-xs text-muted">Suggested from keywords: {i.suggestion_basis?.join(", ")}. Keyword rules are unvalidated.</span></p>
                ) : <p className="text-muted">None suggested.</p>}
                {officer && (
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <select aria-label="Confirm department" className={`${inputCls} w-auto`} defaultValue="" onChange={(e) => e.target.value && act("Department confirmed", () => api(`/issues/${i.id}`, { method: "PATCH", json: { department_id: Number(e.target.value) } }))}>
                      <option value="">Confirm or change department…</option>
                      {depts.data?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                    </select>
                    {i.department_id != null && <Button variant="ghost" onClick={() => act("Department cleared", () => api(`/issues/${i.id}`, { method: "PATCH", json: { clear_department: true } }))}>Clear</Button>}
                  </div>
                )}
              </div>
              {officer ? (
                <div className="space-y-2 border-t border-line pt-3">
                  <Field label="Comment (required to escalate, resolve, dismiss or reopen)">
                    <textarea className={`${inputCls} h-16`} value={comment} onChange={(e) => setComment(e.target.value)} />
                  </Field>
                  <div className="flex flex-wrap gap-2">
                    {NEXT[i.status].map((to) => (
                      <Button key={to} variant={to === "dismissed" ? "secondary" : "primary"} disabled={busy}
                        onClick={() => act(`${STATUS_LABELS[to]}`, () => api(`/issues/${i.id}/transition`, { method: "POST", json: { from_status: i.status, to_status: to, comment: comment || null } }))}>
                        {VERB[to]}
                      </Button>
                    ))}
                  </div>
                  <p className="text-xs text-muted">Status never changes automatically. Every change is recorded with your name in the audit log.</p>
                </div>
              ) : <p className="border-t border-line pt-3 text-xs text-muted">Your role cannot change the status.</p>}
            </div>
          </Card>

          <Card title={`Evidence (${i.posts.length}${i.posts.length < i.post_count ? ` of ${i.post_count} shown` : ""})`} actions={<Provenance kind="signal" />}>
            <ul className="divide-y divide-line text-sm">
              {i.posts.map((p) => (
                <li key={p.id} className="py-2.5">
                  <div className="flex flex-wrap items-center gap-2">
                    {p.url ? <a href={p.url} target="_blank" rel="noopener noreferrer" className="font-medium text-navy hover:underline">{p.title}</a> : <span className="font-medium">{p.title}</span>}
                    <Badge tone={SENT[p.sentiment]}>{p.sentiment}</Badge>
                    <span className="text-xs text-muted">{fmtDate(p.published_at ?? p.fetched_at)}</span>
                    {p.mention_term && <span className="text-xs text-muted">· names “{p.mention_term}”</span>}
                  </div>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-muted">These are public posts, not official statements or verified facts. Check related official documents on the <Link className="underline" href="/intel">Intelligence</Link> page.</p>
          </Card>

          <Card title="History">
            <ol className="space-y-2 text-sm">
              {[...i.events].reverse().map((e, k) => (
                <li key={k} className="rounded-lg border border-line p-2.5">
                  <p><IssueStatusBadge status={e.to_status} /> <span className="text-xs text-muted">{fmtDate(e.ts)} · user #{e.user_id}{e.from_status ? ` · from ${STATUS_LABELS[e.from_status]}` : ""}</span></p>
                  {e.comment && <p className="mt-1">{e.comment}</p>}
                </li>
              ))}
            </ol>
          </Card>
        </div>

        <Card title="Why this priority?" actions={<Provenance kind="ai" />} className="h-fit">
          <PriorityBreakdown p={i.priority} />
        </Card>
      </div>
    </Shell>
  );
}
