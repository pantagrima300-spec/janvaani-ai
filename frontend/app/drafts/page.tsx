"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import Shell from "@/components/Shell";
import { Badge, Card, Empty, ErrorBox, Spinner, StatusBadge, Table, fmtDate, inputCls, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { Draft } from "@/lib/types";
import { FORMAT_LABEL, STATUS_LABEL } from "@/lib/workflow";

function List() {
  const router = useRouter();
  const status = useSearchParams().get("status") ?? "";
  const { data, error, loading, reload } = useLoad(
    () => api<Draft[]>(`/drafts?limit=100${status ? `&status=${status}` : ""}`), [status]);

  return (
    <Card title="All drafts" actions={
      <div className="flex items-center gap-2">
        <select aria-label="Filter by status" className={`${inputCls} w-auto`} value={status}
          onChange={(e) => router.push(e.target.value ? `/drafts?status=${e.target.value}` : "/drafts")}>
          <option value="">All statuses</option>
          {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <Link href="/drafts/new" className="rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-navy-dark">New draft</Link>
      </div>}>
      {error && <ErrorBox message={error} onRetry={reload} />}
      {loading ? <Spinner /> : data && data.length === 0 ? <Empty>No drafts{status ? " with this status" : " yet"}.</Empty> : (
        <Table head={["Title", "Format", "Lang", "Status", "Updated"]}>
          {data?.map((d) => (
            <tr key={d.id}>
              <td><Link href={`/drafts/${d.id}`} className="font-medium text-navy hover:underline">{d.title}</Link>
                {d.sources && <span className="ml-2"><Badge tone="warn">AI-assisted</Badge></span>}</td>
              <td>{FORMAT_LABEL[d.format]}</td><td>{d.language}</td><td><StatusBadge status={d.status} /></td>
              <td className="whitespace-nowrap text-muted">{fmtDate(d.updated_at)}</td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  );
}

export default function DraftsPage() {
  return <Shell title="Drafts" subtitle="Every draft needs review and approval by a person before it can be published."><Suspense fallback={<Spinner />}><List /></Suspense></Shell>;
}
