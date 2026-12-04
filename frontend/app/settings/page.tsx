"use client";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Badge, Button, Card, ErrorBox, Field, Notice, Spinner, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { AdminSettings } from "@/lib/types";

export default function SettingsPage() {
  const { data, error, loading, reload } = useLoad(() => api<AdminSettings>("/admin/settings"));
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [feat, setFeat] = useState<Record<string, boolean> | null>(null);
  const [ai, setAi] = useState<{ llm_provider: string; ollama_llm_model: string; gemini_model: string; confirm: boolean } | null>(null);

  const f = feat ?? Object.fromEntries((data?.features ?? []).map((x) => [x.key, x.enabled]));
  const a = ai ?? (data ? { llm_provider: data.ai.llm_provider, ollama_llm_model: data.ai.ollama_llm_model, gemini_model: data.ai.gemini_model, confirm: false } : null);

  async function save(label: string, path: string, body: object) {
    setBusy(true); setErr(null); setOk(null);
    try { await api(path, { method: "PUT", json: body }); setOk(label); setFeat(null); setAi(null); reload(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <Shell title="Settings" subtitle="Applies to this whole installation. Every change is recorded in the audit log." perm="system.admin">
      {error && <ErrorBox message={error} onRetry={reload} />}
      {err && <ErrorBox message={err} />}
      {ok && <Notice message={`${ok} saved.`} />}
      {loading || !data || !a ? <Spinner /> : (
        <>
          <Card title="Modules">
            <p className="mb-3 text-sm text-muted">Switching a module off blocks it on the server as well as hiding it from the menu. Existing data is kept.</p>
            <ul className="divide-y divide-line">
              {data.features.map((x) => (
                <li key={x.key} className="py-2.5">
                  <label className="flex items-center justify-between gap-3 text-sm">
                    <span><span className="font-medium capitalize">{x.key}</span><span className="block text-xs text-muted">{x.label}</span></span>
                    <input type="checkbox" className="h-5 w-5 accent-[#17375e]" checked={!!f[x.key]} onChange={(e) => setFeat({ ...f, [x.key]: e.target.checked })} aria-label={`${x.key} enabled`} />
                  </label>
                </li>
              ))}
            </ul>
            <div className="mt-3"><Button disabled={busy || feat === null} onClick={() => save("Modules", "/admin/settings/features", { features: f })}>Save modules</Button></div>
          </Card>

          <Card title="AI provider" actions={data.ai.sends_data_off_premises ? <Badge tone="bad">Sends data to Google</Badge> : <Badge tone="good">Local model</Badge>}>
            <div className="grid gap-3 md:grid-cols-3">
              <Field label="Language model provider">
                <select className={inputCls} value={a.llm_provider} onChange={(e) => setAi({ ...a, llm_provider: e.target.value, confirm: false })}>
                  <option value="ollama">Ollama (runs on your server)</option><option value="gemini">Gemini (Google cloud)</option><option value="none">None (generation off)</option>
                </select>
              </Field>
              <Field label="Ollama model"><input className={inputCls} value={a.ollama_llm_model} onChange={(e) => setAi({ ...a, ollama_llm_model: e.target.value })} /></Field>
              <Field label="Gemini model"><input className={inputCls} value={a.gemini_model} onChange={(e) => setAi({ ...a, gemini_model: e.target.value })} /></Field>
            </div>
            {a.llm_provider === "gemini" && !data.ai.sends_data_off_premises && (
              <div role="alert" className="mt-3 rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-900">
                <p><strong>Gemini sends prompts and retrieved official-document text to Google.</strong> Use it only if that is permitted for this data.</p>
                <label className="mt-2 flex items-center gap-2"><input type="checkbox" checked={a.confirm} onChange={(e) => setAi({ ...a, confirm: e.target.checked })} /> I confirm this is permitted</label>
              </div>
            )}
            <p className="mt-3 text-xs text-muted">
              API key: <strong>{data.ai.gemini_key_configured ? "configured on the server" : "not configured"}</strong>. Keys are never stored here or shown in the browser; set them in the server environment.
              {!data.ai.gemini_key_configured && " Gemini cannot be selected until a key is set."}
            </p>
            <div className="mt-3">
              <Button disabled={busy || ai === null || (a.llm_provider === "gemini" && !data.ai.sends_data_off_premises && !a.confirm)}
                onClick={() => save("AI provider", "/admin/settings/ai", { llm_provider: a.llm_provider, ollama_llm_model: a.ollama_llm_model, gemini_model: a.gemini_model, confirm_external: a.confirm })}>Save AI provider</Button>
            </div>
          </Card>

          <Card title="Set in the server environment (read-only here)">
            <dl className="grid gap-2 text-sm md:grid-cols-2">
              <div><dt className="text-xs text-muted">Embedding model in use</dt><dd><code>{data.read_only.embedder ?? "unavailable"}</code></dd></div>
              <div><dt className="text-xs text-muted">Environment</dt><dd><code>{data.read_only.environment}</code></dd></div>
            </dl>
            <p className="mt-2 text-xs text-muted">{data.read_only.note}</p>
          </Card>
        </>
      )}
    </Shell>
  );
}
