"use client";
import { useState } from "react";
import Shell from "@/components/Shell";
import { UsageChart } from "@/components/charts";
import { Card, Empty, ErrorBox, Spinner, Table, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { UsageReport } from "@/lib/types";

const LABEL: Record<string, string> = { generate: "AI draft generation", search: "Knowledge-base search", ingest: "Feed ingestion", login: "Sign-ins" };

export default function UsagePage() {
  const [days, setDays] = useState(14);
  const { data, error, loading, reload } = useLoad(() => api<UsageReport>(`/admin/usage?days=${days}`), [days]);
  const empty = data && Object.values(data.totals).every((t) => t.count === 0);

  return (
    <Shell title="Usage" subtitle="How often each operation ran. Counts and timings only: no prompts or document text are stored, and no cost is estimated." perm="system.admin">
      <div className="flex justify-end">
        <select aria-label="Period" className={`${inputCls} w-auto`} value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 14, 30, 90].map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </select>
      </div>
      {error && <ErrorBox message={error} onRetry={reload} />}
      {loading ? <Spinner /> : data && (empty ? <Card><Empty>No metered activity in this period yet.</Empty></Card> : (
        <>
          <Card title="Operations">
            <Table head={["Operation", "Runs", "Errors", "Average", "Slowest 5%", "Units"]}>
              {Object.entries(data.totals).map(([k, t]) => (
                <tr key={k}>
                  <td className="font-medium">{LABEL[k] ?? k}</td><td className="tabular-nums">{t.count}</td>
                  <td className={`tabular-nums ${t.errors ? "text-neg" : ""}`}>{t.errors}</td>
                  <td className="tabular-nums">{t.avg_ms == null ? "–" : `${t.avg_ms} ms`}</td><td className="tabular-nums">{t.p95_ms == null ? "–" : `${t.p95_ms} ms`}</td>
                  <td className="tabular-nums text-muted">{k === "generate" ? `${t.units} chars out` : k === "ingest" ? `${t.units} new posts` : "–"}</td>
                </tr>
              ))}
            </Table>
            <p className="mt-2 text-xs text-muted">A refusal for insufficient evidence counts as a normal run, not an error. Days are IST.{data.truncated && " Very large period: oldest events omitted."}</p>
          </Card>
          <Card title="Runs per day"><UsageChart daily={data.daily} kinds={Object.keys(data.totals)} labels={LABEL} /></Card>
          <Card title="Most active users (excluding sign-ins)">
            {data.top_users.length === 0 ? <Empty>No user activity.</Empty> : (
              <Table head={["User", "Operations"]}>{data.top_users.map((u) => <tr key={u.user_id}><td>{u.email ?? `user #${u.user_id}`}</td><td className="tabular-nums">{u.operations}</td></tr>)}</Table>
            )}
          </Card>
        </>
      ))}
    </Shell>
  );
}
