"use client";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { DistrictRow, TrendPoint } from "@/lib/types";

// Mirrors the CSS tokens in globals.css (recharts needs literal colours).
export const COLORS = { neg: "#b42318", neu: "#7b8798", pos: "#1b7f5c", accent: "#2b5ea7", grid: "#e6e9ee", axis: "#566274" };
const AXIS = { fontSize: 12, fill: COLORS.axis };

const shortDate = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" });

/** Collapsible table twin of a chart: screen readers and anyone who wants exact numbers. */
function DataTable({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <details className="mt-3 text-xs text-muted">
      <summary className="cursor-pointer select-none hover:text-ink">View as table</summary>
      <div className="mt-2 max-h-56 overflow-auto">
        <table className="w-full text-left">
          <thead><tr>{head.map((h) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i} className="border-t border-line">{r.map((c, j) => <td key={j} className="py-1 pr-3 tabular-nums">{c}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </details>
  );
}

export function TrendChart({ points }: { points: TrendPoint[] }) {
  const data = points.map((p) => ({ ...p, label: shortDate(p.date) }));
  return (
    <figure aria-label="Posts per day by sentiment">
      <div className="h-64 w-full">
        <ResponsiveContainer>
          <BarChart data={data} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
            <CartesianGrid stroke={COLORS.grid} vertical={false} />
            <XAxis dataKey="label" tick={AXIS} tickLine={false} axisLine={false} interval="preserveStartEnd" minTickGap={16} />
            <YAxis tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} />
            <Tooltip cursor={{ fill: "#f3f5f8" }} />
            <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="negative" name="Negative" stackId="s" fill={COLORS.neg} />
            <Bar dataKey="neutral" name="Neutral" stackId="s" fill={COLORS.neu} />
            <Bar dataKey="positive" name="Positive" stackId="s" fill={COLORS.pos} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <DataTable head={["Date", "Negative", "Neutral", "Positive"]} rows={points.map((p) => [p.date, p.negative, p.neutral, p.positive])} />
    </figure>
  );
}

export function DistrictChart({ rows }: { rows: DistrictRow[] }) {
  const data = rows.slice(0, 13).map((r) => ({ name: r.district, negative: r.negative, other: r.posts - r.negative }));
  const h = Math.max(160, data.length * 32 + 40);
  return (
    <figure aria-label="Posts by district">
      <div style={{ height: h }} className="w-full">
        <ResponsiveContainer>
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 12, left: 4, bottom: 0 }}>
            <CartesianGrid stroke={COLORS.grid} horizontal={false} />
            <XAxis type="number" tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} />
            <YAxis type="category" dataKey="name" tick={AXIS} tickLine={false} axisLine={false} width={110} />
            <Tooltip cursor={{ fill: "#f3f5f8" }} />
            <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="negative" name="Negative" stackId="d" fill={COLORS.neg} />
            <Bar dataKey="other" name="Neutral + positive" stackId="d" fill={COLORS.accent} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <DataTable head={["District", "Posts", "Negative"]} rows={rows.map((r) => [r.district, r.posts, r.negative])} />
    </figure>
  );
}

const KIND_COLORS = ["#2b5ea7", "#1b7f5c", "#d9731a", "#7b8798", "#8a4fb5"];

export function UsageChart({ daily, kinds, labels }: { daily: ({ date: string } & Record<string, number | string>)[]; kinds: string[]; labels: Record<string, string> }) {
  const data = daily.map((d) => ({ ...d, label: shortDate(d.date) }));
  return (
    <figure aria-label="Operations per day">
      <div className="h-64 w-full">
        <ResponsiveContainer>
          <BarChart data={data} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
            <CartesianGrid stroke={COLORS.grid} vertical={false} />
            <XAxis dataKey="label" tick={AXIS} tickLine={false} axisLine={false} interval="preserveStartEnd" minTickGap={16} />
            <YAxis tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} />
            <Tooltip cursor={{ fill: "#f3f5f8" }} />
            <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
            {kinds.map((k, i) => <Bar key={k} dataKey={k} name={labels[k] ?? k} stackId="u" fill={KIND_COLORS[i % KIND_COLORS.length]} />)}
          </BarChart>
        </ResponsiveContainer>
      </div>
      <DataTable head={["Date", ...kinds.map((k) => labels[k] ?? k)]} rows={daily.map((d) => [d.date, ...kinds.map((k) => Number(d[k] ?? 0))])} />
    </figure>
  );
}
