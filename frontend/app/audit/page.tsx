"use client";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Button, Card, Empty, ErrorBox, Notice, Spinner, Table, fmtDate, inputCls, useLoad } from "@/components/ui";
import { api, downloadFile } from "@/lib/api";
import type { AnchorInfo, AuditEntry, ChainStatus } from "@/lib/types";

const PAGE = 50;

export default function AuditPage() {
  const [action, setAction] = useState("");
  const [applied, setApplied] = useState("");
  const [offset, setOffset] = useState(0);
  const [chain, setChain] = useState<ChainStatus | null>(null);
  const [anchorIn, setAnchorIn] = useState("");
  const [anchorInfo, setAnchorInfo] = useState<AnchorInfo | null>(null);
  const [chainErr, setChainErr] = useState<string | null>(null);
  const { data, error, loading, reload } = useLoad(
    () => api<AuditEntry[]>(`/audit?limit=${PAGE}&offset=${offset}${applied ? `&action=${encodeURIComponent(applied)}` : ""}`), [applied, offset]);

  const [rep, setRep] = useState({ from: "", to: "" });
  const [repBusy, setRepBusy] = useState(false);
  const [repErr, setRepErr] = useState<string | null>(null);
  async function report() {
    setRepBusy(true); setRepErr(null);
    const q = new URLSearchParams();
    if (rep.from) q.set("date_from", rep.from);
    if (rep.to) q.set("date_to", rep.to);
    if (applied) q.set("action", applied);
    try { await downloadFile(`/audit/report.pdf?${q}`, "audit-report.pdf"); reload(); }
    catch (e) { setRepErr((e as Error).message); } finally { setRepBusy(false); }
  }

  async function verify() {
    setChainErr(null); setChain(null);
    const q = anchorIn.trim() ? `?anchor=${encodeURIComponent(anchorIn.trim())}` : "";
    try { setChain(await api<ChainStatus>(`/audit/verify${q}`)); } catch (e) { setChainErr((e as Error).message); }
  }
  async function showAnchor() {
    setChainErr(null);
    try { setAnchorInfo(await api<AnchorInfo>("/audit/anchor")); } catch (e) { setChainErr((e as Error).message); }
  }

  return (
    <Shell title="Audit log" subtitle="Append-only, hash-chained record of who did what and when." perm="audit.view">
      <Card title="Integrity" actions={<Button variant="secondary" onClick={verify}>Verify hash chain</Button>}>
        <p className="text-sm text-muted">Entries are append-only and hash-chained, and newer entries also carry a keyed signature that only the server can produce.
          Verification recomputes every hash and signature from the first entry. A chain alone cannot show that the <em>newest</em> entries were removed:
          record the anchor below somewhere outside this system, and paste it back here later to prove nothing newer was deleted.</p>
        <label className="mt-3 block text-sm"><span className="mb-1 block font-medium text-slate-700">Previously recorded anchor (optional)</span>
          <input className={inputCls} placeholder="e.g. 1234:ab12…  (id:hash)" value={anchorIn} onChange={(e) => setAnchorIn(e.target.value)} /></label>
        {chainErr && <div className="mt-2"><ErrorBox message={chainErr} /></div>}
        {chain && (chain.ok ? <div className="mt-2"><Notice message={`Chain intact: ${chain.entries} entries, ${chain.keyed_entries} signed${chain.legacy_entries ? `, ${chain.legacy_entries} older entries without a signature (hash-chained only)` : ""}.${chain.anchor_status === "ok" ? " The recorded anchor matches." : ""}`} /></div>
          : <div className="mt-2"><ErrorBox message={`${chain.first_bad_id != null ? `Problem at entry #${chain.first_bad_id}. ` : ""}${chain.reason ?? "Verification failed."} Investigate immediately.`} /></div>)}
        <div className="mt-4 border-t border-line pt-3">
          <Button variant="secondary" onClick={showAnchor}>Show current anchor</Button>
          {anchorInfo && (anchorInfo.anchor
            ? <p className="mt-2 break-all text-sm"><code>{anchorInfo.anchor}</code> <span className="text-muted">({anchorInfo.entries} entries). {anchorInfo.note}</span></p>
            : <p className="mt-2 text-sm text-muted">The audit log is empty.</p>)}
        </div>
      </Card>
      <Card title="Compliance report (PDF)">
        <p className="mb-3 text-sm text-muted">Generates a printable PDF of the audit trail with the hash-chain verification result.
          Dates are IST calendar days. {applied ? <>The current action filter (<code>{applied}</code>) is applied.</> : "All actions are included."} Each download is itself logged.</p>
        {repErr && <div className="mb-3"><ErrorBox message={repErr} /></div>}
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-sm"><span className="mb-1 block font-medium text-slate-700">From</span>
            <input type="date" className={inputCls} value={rep.from} max={rep.to || undefined} onChange={(e) => setRep({ ...rep, from: e.target.value })} /></label>
          <label className="text-sm"><span className="mb-1 block font-medium text-slate-700">To</span>
            <input type="date" className={inputCls} value={rep.to} min={rep.from || undefined} onChange={(e) => setRep({ ...rep, to: e.target.value })} /></label>
          <Button disabled={repBusy} onClick={report}>{repBusy ? "Generating…" : "Download PDF report"}</Button>
        </div>
      </Card>
      <Card title="Entries">
        <form className="mb-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); setOffset(0); setApplied(action.trim()); }}>
          <input aria-label="Filter by action" className={inputCls} placeholder="Filter by exact action, e.g. draft.approve" value={action} onChange={(e) => setAction(e.target.value)} />
          <Button type="submit" variant="secondary">Filter</Button>
        </form>
        {error && <ErrorBox message={error} onRetry={reload} />}
        {loading ? <Spinner /> : data && data.length === 0 ? <Empty>No entries match.</Empty> : (
          <Table dense head={["#", "Time", "User", "Action", "Entity", "IP", "Details"]}>
            {data?.map((a) => (
              <tr key={a.id}>
                <td className="tabular-nums">{a.id}</td><td className="whitespace-nowrap">{fmtDate(a.ts)}</td><td>{a.user_id ?? "—"}</td>
                <td className="font-medium">{a.action}</td><td>{a.entity_type ? (a.entity_id != null ? `${a.entity_type} #${a.entity_id}` : a.entity_type) : "—"}</td><td>{a.ip_address ?? "—"}</td>
                <td><pre className="max-w-md whitespace-pre-wrap break-words text-muted">{a.details ? JSON.stringify(a.details, null, 1) : ""}</pre></td>
              </tr>
            ))}
          </Table>
        )}
        <div className="mt-3 flex gap-2">
          <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Newer</Button>
          <Button variant="secondary" disabled={!data || data.length < PAGE} onClick={() => setOffset(offset + PAGE)}>Older</Button>
        </div>
      </Card>
    </Shell>
  );
}
