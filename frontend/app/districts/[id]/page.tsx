"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import Shell from "@/components/Shell";
import { IssueStatusBadge, PriorityBadge } from "@/components/issues";
import { Badge, Card, Empty, ErrorBox, Provenance, Spinner, StatCard, Table, fmtDate, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { DistrictOverview, Issue, Post } from "@/lib/types";

const SENT = { negative: "bad", neutral: "neutral", positive: "good" } as const;

export default function District() {
  const id = Number(useParams<{ id: string }>().id);
  const ov = useLoad(() => api<DistrictOverview>("/districts/overview?days=7"));
  const issues = useLoad(() => api<Issue[]>(`/issues?district_id=${id}`), [id]);
  const posts = useLoad(() => api<Post[]>(`/intel/posts?district_id=${id}&limit=20`), [id]);
  const row = ov.data?.districts.find((d) => d.district_id === id);

  if (ov.loading) return <Shell title="District"><Spinner /></Shell>;
  if (ov.error) return <Shell title="District"><ErrorBox message={ov.error} onRetry={ov.reload} /></Shell>;
  if (!row) return <Shell title="District"><ErrorBox message="District not found or not available to your account." /></Shell>;

  return (
    <Shell title={row.name} subtitle="Last 7 days of public posts attributed to this district, and the issues people have opened for it.">
      <p className="text-sm"><Link href="/districts" className="text-navy underline">All districts</Link></p>
      <div className="grid grid-cols-3 gap-3">
        <StatCard label="Posts (7 days)" value={row.posts} />
        <StatCard label="Negative share" value={row.negative_share == null ? "–" : `${Math.round(row.negative_share * 100)}%`} hint="Lexicon, unvalidated" />
        <StatCard label="Active issues" value={row.active_issues} />
      </div>

      <Card title="Issues" actions={<Provenance kind="ai" />}>
        {issues.error ? <ErrorBox message={issues.error} onRetry={issues.reload} /> : issues.loading ? <Spinner /> :
          !issues.data || issues.data.length === 0 ? <Empty>No issues for this district. Create one from a topic on the <Link className="underline" href="/issues">Issues</Link> page.</Empty> : (
            <Table head={["Priority", "Issue", "Department", "Status"]}>
              {issues.data.map((i) => (
                <tr key={i.id}>
                  <td className="whitespace-nowrap"><PriorityBadge p={i.priority} /></td>
                  <td><Link href={`/issues/${i.id}`} className="font-medium text-navy hover:underline">{i.title}</Link></td>
                  <td>{i.department ?? <span className="text-muted">{i.suggested_department ? `${i.suggested_department} (suggested)` : "—"}</span>}</td>
                  <td><IssueStatusBadge status={i.status} /></td>
                </tr>
              ))}
            </Table>
          )}
      </Card>

      <Card title="Recent posts" actions={<Provenance kind="signal" />}>
        {posts.error ? <ErrorBox message={posts.error} onRetry={posts.reload} /> : posts.loading ? <Spinner /> :
          !posts.data || posts.data.length === 0 ? <Empty>No posts attributed to this district in the system yet.</Empty> : (
            <ul className="divide-y divide-line text-sm">
              {posts.data.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-2 py-2">
                  {p.url ? <a href={p.url} target="_blank" rel="noopener noreferrer" className="font-medium text-navy hover:underline">{p.title}</a> : <span className="font-medium">{p.title}</span>}
                  <Badge tone={SENT[p.sentiment]}>{p.sentiment}</Badge>
                  <span className="text-xs text-muted">{fmtDate(p.published_at ?? p.fetched_at)}{p.district_id == null && p.mention_term ? ` · district inferred from “${p.mention_term}”` : ""}</span>
                </li>
              ))}
            </ul>
          )}
      </Card>
    </Shell>
  );
}
