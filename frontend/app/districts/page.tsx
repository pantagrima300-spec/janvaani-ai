"use client";
import Link from "next/link";
import Shell from "@/components/Shell";
import { Card, Empty, ErrorBox, Provenance, Spinner, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { DistrictOverview } from "@/lib/types";

export default function Districts() {
  const { data, error, loading, reload } = useLoad(() => api<DistrictOverview>("/districts/overview?days=7"));
  return (
    <Shell title="Districts" subtitle="State, then district, then issue. Counts cover the last 7 days of public posts.">
      {error && <ErrorBox message={error} onRetry={reload} />}
      {loading ? <Spinner /> : data && (
        <>
          <div role="note" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">{data.note}</div>
          {data.districts.every((d) => d.posts === 0 && d.active_issues === 0) ? (
            <Card><Empty>No district activity yet. Add feeds on the Sources page and run ingestion.</Empty></Card>
          ) : null}
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {data.districts.map((d) => (
              <Link key={d.district_id} href={`/districts/${d.district_id}`} className="rounded-xl border border-line bg-white p-4 shadow-sm transition hover:border-navy hover:shadow">
                <div className="flex items-start justify-between gap-2">
                  <h2 className="font-semibold text-navy">{d.name}</h2>
                  <Provenance kind="signal" />
                </div>
                <dl className="mt-3 grid grid-cols-3 gap-2 text-center">
                  <div><dd className="text-2xl font-bold tabular-nums text-navy">{d.posts}</dd><dt className="text-xs text-muted">posts</dt></div>
                  <div><dd className={`text-2xl font-bold tabular-nums ${d.negative_share != null && d.negative_share >= 0.4 ? "text-neg" : "text-navy"}`}>{d.negative_share == null ? "–" : `${Math.round(d.negative_share * 100)}%`}</dd><dt className="text-xs text-muted">negative</dt></div>
                  <div><dd className="text-2xl font-bold tabular-nums text-navy">{d.active_issues}</dd><dt className="text-xs text-muted">active issues</dt></div>
                </dl>
                <p className="mt-3 truncate text-xs text-muted">{d.top_issue ? `Top issue: ${d.top_issue.title} (${d.top_issue.score})` : "No active issues"}</p>
              </Link>
            ))}
          </div>
          {data.unassigned_posts > 0 && <p className="text-xs text-muted">{data.unassigned_posts} post(s) could not be tied to any district and are not counted above.</p>}
        </>
      )}
    </Shell>
  );
}
