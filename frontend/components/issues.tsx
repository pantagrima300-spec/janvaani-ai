"use client";
import { Badge } from "@/components/ui";
import type { IssueStatus, Priority } from "@/lib/types";

const STATUS: Record<IssueStatus, { label: string; tone: "info" | "warn" | "bad" | "good" | "neutral" }> = {
  open: { label: "Open", tone: "info" }, monitoring: { label: "Monitoring", tone: "neutral" }, escalated: { label: "Escalated", tone: "bad" },
  resolved: { label: "Resolved", tone: "good" }, dismissed: { label: "Dismissed", tone: "neutral" },
};
export const STATUS_LABELS = Object.fromEntries(Object.entries(STATUS).map(([k, v]) => [k, v.label])) as Record<IssueStatus, string>;
export const IssueStatusBadge = ({ status }: { status: IssueStatus }) => <Badge tone={STATUS[status].tone}>{STATUS[status].label}</Badge>;

const BAND_TONE = { low: "neutral", medium: "warn", high: "bad" } as const;
export const PriorityBadge = ({ p }: { p: Priority }) => (
  <Badge tone={BAND_TONE[p.band]}>{p.score} · {p.band}</Badge>
);

const LABEL: Record<string, string> = {
  volume: "Volume", growth: "Growth vs baseline", negativity: "Negative share", sources: "Source corroboration", spread: "District spread",
};

/** Shows exactly how the score is built: each component's evidence, weight and points. */
export function PriorityBreakdown({ p }: { p: Priority }) {
  return (
    <div>
      <p className="mb-3 text-sm"><span className="text-3xl font-bold tabular-nums text-navy">{p.score}</span> <span className="text-muted">/ 100 · {p.band} priority</span></p>
      <ul className="space-y-3">
        {p.components.map((c) => (
          <li key={c.key} className="text-sm">
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-medium">{LABEL[c.key] ?? c.key}</span>
              <span className="tabular-nums text-muted">+{c.contribution} <span className="text-xs">of {Math.round(c.weight * 100)}</span></span>
            </div>
            <div className="mt-1 h-2 overflow-hidden rounded-full bg-paper" role="img" aria-label={`${LABEL[c.key] ?? c.key}: ${Math.round(c.value * 100)}% of its maximum`}>
              <div className="h-full bg-accent" style={{ width: `${Math.round(c.value * 100)}%` }} />
            </div>
            <p className="mt-0.5 text-xs text-muted">{c.detail}</p>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-muted">{p.caveat}</p>
    </div>
  );
}
