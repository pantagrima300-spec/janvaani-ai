"use client";
import Link from "next/link";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Button, Card, Empty, ErrorBox, Field, Notice, Provenance, Spinner, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Draft, DraftFormat, KbDocument, KbStatus, SearchHit } from "@/lib/types";
import { FORMAT_LABEL, LANGUAGES, can } from "@/lib/workflow";

function Upload({ onDone }: { onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [ref, setRef] = useState("");
  const [lang, setLang] = useState("en");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true); setErr(null); setOk(false);
    const form = new FormData();
    form.append("file", file); form.append("title", title); form.append("language", lang);
    if (ref) form.append("source_ref", ref);
    try { await api("/knowledge/documents", { method: "POST", form }); setOk(true); setFile(null); setTitle(""); setRef(""); (e.target as HTMLFormElement).reset(); onDone(); }
    catch (x) { setErr((x as Error).message); }
    finally { setBusy(false); }
  }
  return (
    <Card title="Add an official document" actions={<Provenance kind="official" />}>
      <form onSubmit={submit} className="grid gap-3 md:grid-cols-2">
        {err && <div className="md:col-span-2"><ErrorBox message={err} /></div>}
        {ok && <div className="md:col-span-2"><Notice message="Document indexed." /></div>}
        <Field label="File (.pdf, .txt, .md — max 10 MB)"><input className={inputCls} type="file" accept=".pdf,.txt,.md" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
        <Field label="Title"><input className={inputCls} required minLength={3} value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
        <Field label="Source reference (gazette no., URL…)"><input className={inputCls} value={ref} onChange={(e) => setRef(e.target.value)} /></Field>
        <Field label="Language"><select className={inputCls} value={lang} onChange={(e) => setLang(e.target.value)}>
          {Object.entries(LANGUAGES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        <div className="md:col-span-2"><Button type="submit" disabled={busy || !file}>{busy ? "Indexing…" : "Upload and index"}</Button>
          <span className="ml-3 text-xs text-muted">Scanned (image-only) PDFs are not supported.</span></div>
      </form>
    </Card>
  );
}

function Generate() {
  const [topic, setTopic] = useState("");
  const [format, setFormat] = useState<DraftFormat>("press_note");
  const [lang, setLang] = useState("en");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<Draft | null>(null);

  async function go(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null); setRes(null);
    try { setRes((await api<{ draft: Draft }>("/knowledge/generate", { method: "POST", json: { topic, format, language: lang } })).draft); }
    catch (x) { setErr((x as Error).message); }
    finally { setBusy(false); }
  }
  return (
    <Card title="Generate a draft from official sources" actions={<Provenance kind="ai" />}>
      <form onSubmit={go} className="space-y-3">
        {err && <ErrorBox message={err} />}
        <Field label="What should the draft say?"><textarea className={`${inputCls} h-20`} required minLength={5} value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="e.g. Char Dham Yatra registration rules for pilgrims" /></Field>
        <div className="flex flex-wrap gap-3">
          <Field label="Format"><select className={inputCls} value={format} onChange={(e) => setFormat(e.target.value as DraftFormat)}>
            {Object.entries(FORMAT_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <Field label="Language"><select className={inputCls} value={lang} onChange={(e) => setLang(e.target.value)}>
            {Object.entries(LANGUAGES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        </div>
        <Button type="submit" disabled={busy}>{busy ? "Generating… (can take a minute)" : "Generate draft"}</Button>
        <p className="text-xs text-muted">Output is saved as a draft with citations and must pass human review. If the sources are insufficient the request is refused.</p>
      </form>
      {res && <div className="mt-4"><Notice message="Draft created." /> <Link className="text-sm font-medium text-navy underline" href={`/drafts/${res.id}`}>Open draft #{res.id}</Link></div>}
    </Card>
  );
}

function Search() {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function go(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try { setHits(await api<SearchHit[]>("/knowledge/search", { method: "POST", json: { query: q, top_k: 5 } })); }
    catch (x) { setErr((x as Error).message); }
    finally { setBusy(false); }
  }
  return (
    <Card title="Search the knowledge base">
      <form onSubmit={go} className="flex gap-2">
        <input aria-label="Search query" className={inputCls} required minLength={2} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search official documents…" />
        <Button type="submit" disabled={busy}>Search</Button>
      </form>
      {err && <div className="mt-3"><ErrorBox message={err} /></div>}
      {busy && <Spinner label="Searching…" />}
      {hits && !busy && (hits.length === 0 ? <div className="mt-3"><Empty>No documents indexed yet.</Empty></div> : (
        <ul className="mt-3 space-y-2 text-sm">
          {hits.map((h) => (
            <li key={h.chunk_id} className={`rounded-lg border p-3 ${h.above_threshold ? "border-line" : "border-dashed border-line opacity-60"}`}>
              <p className="font-medium">{h.title} <span className="text-xs font-normal text-muted">· match {h.score}{!h.above_threshold && " (below relevance threshold)"}</span></p>
              <p className="mt-1 text-muted">{h.text}</p>
            </li>
          ))}
        </ul>
      ))}
    </Card>
  );
}

export default function Knowledge() {
  const { user } = useAuth();
  const status = useLoad(() => api<KbStatus>("/knowledge/status"));
  const docs = useLoad(() => api<KbDocument[]>("/knowledge/documents"));
  const [err, setErr] = useState<string | null>(null);
  const reload = () => { docs.reload(); status.reload(); };

  async function del(d: KbDocument) {
    if (!confirm(`Permanently delete "${d.title}" from the knowledge base? Existing drafts keep their cited excerpts. This cannot be undone.`)) return;
    setErr(null);
    try { await api(`/knowledge/documents/${d.id}`, { method: "DELETE" }); reload(); } catch (e) { setErr((e as Error).message); }
  }

  return (
    <Shell title="Knowledge base" subtitle="Official documents that grounded drafts must cite. Passages are retrieved, never invented.">
      {status.data && !status.data.semantic && (
        <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          Basic keyword matching is active ({status.data.embedder}); results are not semantic. Install the BGE-M3 model for production use.
        </div>
      )}
      {can(user, "operations.run") && <Upload onDone={reload} />}
      <Card title="Indexed documents" actions={<Provenance kind="official" />}>
        {err && <ErrorBox message={err} />}
        {docs.error && <ErrorBox message={docs.error} onRetry={docs.reload} />}
        {docs.loading ? <Spinner /> : docs.data && docs.data.length === 0 ? <Empty>No documents yet. Officials and administrators can upload official documents.</Empty> : (
          <ul className="divide-y divide-line text-sm">
            {docs.data?.map((d) => (
              <li key={d.id} className="flex items-center justify-between gap-3 py-2">
                <span><strong>{d.title}</strong> <span className="text-muted">{d.source_ref && `· ${d.source_ref} `}· {d.language} · {d.district_id ? `district #${d.district_id}` : "state-wide"}</span></span>
                {can(user, "system.admin") && <Button variant="ghost" onClick={() => del(d)}>Delete</Button>}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Search />
      <Generate />
    </Shell>
  );
}
