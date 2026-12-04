"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Button, Card, ErrorBox, Field, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { District, Draft } from "@/lib/types";
import { FORMAT_LABEL, LANGUAGES } from "@/lib/workflow";

export default function NewDraft() {
  const router = useRouter();
  const { user } = useAuth();
  const districts = useLoad(() => api<District[]>("/districts"));
  const [f, setF] = useState({ title: "", body: "", format: "press_note", language: "en", district_id: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    try {
      const d = await api<Draft>("/drafts", { method: "POST", json: { ...f, district_id: f.district_id ? Number(f.district_id) : null } });
      router.push(`/drafts/${d.id}`);
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <Shell title="New draft">
      <Card>
        <form onSubmit={submit} className="space-y-4">
          {error && <ErrorBox message={error} />}
          <Field label="Title"><input className={inputCls} required minLength={3} maxLength={300} value={f.title} onChange={set("title")} /></Field>
          <div className="grid gap-4 md:grid-cols-3">
            <Field label="Format"><select className={inputCls} value={f.format} onChange={set("format")}>
              {Object.entries(FORMAT_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
            <Field label="Language"><select className={inputCls} value={f.language} onChange={set("language")}>
              {Object.entries(LANGUAGES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
            {user?.district_id == null && (
              <Field label="District (optional)"><select className={inputCls} value={f.district_id} onChange={set("district_id")}>
                <option value="">State-level</option>
                {districts.data?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
            )}
          </div>
          <Field label="Body"><textarea className={`${inputCls} h-64`} required maxLength={20000} value={f.body} onChange={set("body")} /></Field>
          <p className="text-xs text-muted">To generate a draft from official documents, use the Knowledge base page.</p>
          <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Create draft"}</Button>
        </form>
      </Card>
    </Shell>
  );
}
