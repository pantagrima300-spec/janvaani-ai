"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Button, Card, ErrorBox, Field, Notice, Provenance, Spinner, StatusBadge, fmtDate, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { DraftDetail } from "@/lib/types";
import { FORMAT_LABEL, availableActions } from "@/lib/workflow";

function Diff({ text }: { text: string }) {
  return (
    <pre className="max-h-64 overflow-auto rounded bg-slate-50 p-2 text-xs">
      {text.split("\n").map((l, i) => (
        <span key={i} className={`block whitespace-pre-wrap ${l.startsWith("+") && !l.startsWith("+++") ? "bg-green-100 text-green-900" : l.startsWith("-") && !l.startsWith("---") ? "bg-red-100 text-red-900" : "text-muted"}`}>{l || " "}</span>
      ))}
    </pre>
  );
}

export default function DraftPage() {
  const id = useParams<{ id: string }>().id;
  const { user } = useAuth();
  const { data: d, error, loading, reload } = useLoad(() => api<DraftDetail>(`/drafts/${id}`), [id]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [edit, setEdit] = useState<{ title: string; body: string } | null>(null);

  async function run(label: string, fn: () => Promise<unknown>) {
    setBusy(true); setErr(null); setOk(null);
    try { await fn(); setOk(label); setComment(""); setEdit(null); reload(); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  }
  const post = (path: string, json?: unknown) => api(`/drafts/${id}/${path}`, { method: "POST", json });

  async function download() {
    setErr(null);
    try {
      const text = await api<string>(`/drafts/${id}/export`, { text: true });
      const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
      const a = document.createElement("a"); a.href = url; a.download = `draft-${id}.txt`; a.click(); URL.revokeObjectURL(url);
    } catch (e) { setErr((e as Error).message); }
  }

  if (loading && !d) return <Shell title="Draft"><Spinner /></Shell>;
  if (error || !d) return <Shell title="Draft"><ErrorBox message={error ?? "Draft not found"} onRetry={reload} /></Shell>;
  const acts = availableActions(user, d);

  return (
    <Shell title={d.title}>
      {err && <ErrorBox message={err} />}
      {ok && <Notice message={`${ok} — done.`} />}
      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-3 text-sm text-muted">
          <StatusBadge status={d.status} /> {d.sources && <Provenance kind="ai" />} <span>{FORMAT_LABEL[d.format]}</span> <span>Language: {d.language}</span>
          <span>Version {d.version}</span> <span>Author: user #{d.created_by}</span>
          {d.reviewed_by && <span>Reviewer: user #{d.reviewed_by}</span>} {d.approved_by && <span>Approved by: user #{d.approved_by}</span>}
        </div>
        {d.sources && (
          <p className="mb-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
            AI-assisted draft. Automated checks do not guarantee accuracy: verify every statement against the cited sources before approving.
          </p>
        )}
        {d.last_comment && <p className="mb-3 rounded-lg border border-amber-300 bg-amber-50 p-2 text-sm"><strong>Latest reviewer comment:</strong> {d.last_comment}</p>}
        {edit ? (
          <div className="space-y-3">
            <Field label="Title"><input className={inputCls} value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} /></Field>
            <Field label="Body"><textarea className={`${inputCls} h-64`} value={edit.body} onChange={(e) => setEdit({ ...edit, body: e.target.value })} /></Field>
            <div className="flex gap-2">
              <Button disabled={busy} onClick={() => run("Changes saved", () => api(`/drafts/${id}`, { method: "PATCH", json: { ...edit, expected_version: d.version } }))}>Save changes</Button>
              <Button variant="secondary" onClick={() => setEdit(null)}>Cancel</Button>
            </div>
          </div>
        ) : <p className="whitespace-pre-wrap text-sm leading-relaxed">{d.body}</p>}
      </Card>

      {!edit && acts.length > 0 && (
        <Card title="Actions">
          <div className="space-y-3">
            {(acts.includes("review") || acts.includes("approve")) && (
              <Field label="Comment (required when returning or rejecting)">
                <textarea className={`${inputCls} h-20`} value={comment} onChange={(e) => setComment(e.target.value)} />
              </Field>
            )}
            <div className="flex flex-wrap gap-2">
              {acts.includes("edit") && <Button variant="secondary" onClick={() => setEdit({ title: d.title, body: d.body })}>Edit</Button>}
              {acts.includes("submit") && <Button disabled={busy} onClick={() => run("Submitted for review", () => post("submit"))}>Submit for review</Button>}
              {acts.includes("review") && <>
                <Button disabled={busy} onClick={() => run("Forwarded for approval", () => post("review", { decision: "forward", comment: comment || null }))}>Forward for approval</Button>
                <Button variant="danger" disabled={busy || !comment.trim()} onClick={() => run("Returned to author", () => post("review", { decision: "return", comment }))}>Return to author</Button></>}
              {acts.includes("approve") && <>
                <Button disabled={busy} onClick={() => run("Approved", () => post("approve", { decision: "approve", comment: comment || null }))}>Approve</Button>
                <Button variant="danger" disabled={busy || !comment.trim()} onClick={() => run("Rejected", () => post("approve", { decision: "reject", comment }))}>Reject</Button></>}
              {acts.includes("publish") && <Button disabled={busy} onClick={() => run("Marked as published", () => post("publish"))}>Mark as published</Button>}
              {acts.includes("export") && <Button variant="secondary" onClick={download}>Export (.txt)</Button>}
            </div>
            {acts.includes("publish") && <p className="text-xs text-muted">Publishing records the status only; no external channel is connected yet.</p>}
          </div>
        </Card>
      )}

      {d.sources && d.sources.length > 0 && (
        <Card title="Sources cited" actions={<Provenance kind="official" />}>
          <ol className="space-y-2 text-sm">
            {d.sources.map((s) => (
              <li key={s.n} className="rounded-lg border border-line p-3">
                <p className="font-medium">[{s.n}] {s.title}{s.source_ref && <span className="font-normal text-muted"> — {s.source_ref}</span>} <span className="text-xs text-muted">(match {s.score})</span></p>
                <p className="mt-1 text-muted">{s.excerpt}</p>
              </li>
            ))}
          </ol>
        </Card>
      )}

      <Card title="Revision history">
        <ul className="space-y-3">
          {[...d.revisions].reverse().map((r) => (
            <li key={r.version}>
              <p className="mb-1 text-sm font-medium">Version {r.version} · user #{r.edited_by} · <span className="font-normal text-muted">{fmtDate(r.created_at)}</span></p>
              <Diff text={r.diff} />
            </li>
          ))}
        </ul>
      </Card>
    </Shell>
  );
}
