"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { useAuth } from "@/lib/auth";
import { can, canManageUsers, ROLE_LABEL } from "@/lib/workflow";
import type { Permission } from "@/lib/types";
import { Spinner, useLoad } from "./ui";
import { api } from "@/lib/api";
import type { Features } from "@/lib/types";

// 24x24 stroke icons (decorative; the text label carries the meaning)
const ICONS: Record<string, string> = {
  dash: "M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z",
  draft: "M4 4h12l4 4v12H4V4zm4 8h8m-8 4h8",
  intel: "M3 17l6-6 4 4 8-9M15 6h6v6",
  kb: "M5 4h10a3 3 0 013 3v13H8a3 3 0 01-3-3V4zm3 0v13",
  src: "M5 12a7 7 0 017 7M5 5a14 14 0 0114 14M6 19h.01",
  audit: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3zm-3 9l2 2 4-4",
  map: "M9 4l6 2 6-2v14l-6 2-6-2-6 2V6l6-2zm0 0v14m6-12v14",
  flag: "M5 21V4m0 0h11l-2 4 2 4H5",
  cog: "M4 7h9m4 0h3M4 17h3m4 0h9M15 4v6M9 14v6",
  users: "M16 11a3 3 0 100-6m-8 6a3 3 0 100-6m-5 13v-1a5 5 0 015-5h2a5 5 0 015 5v1m3-7a4 4 0 014 4v1",
};
const Icon = ({ name }: { name: string }) => (
  <svg aria-hidden viewBox="0 0 24 24" className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path d={ICONS[name]} />
  </svg>
);

const NAV: { href: string; label: string; icon: string; perm?: Permission | "users"; feature?: string }[] = [
  { href: "/", label: "Dashboard", icon: "dash" },
  { href: "/drafts", label: "Drafts", icon: "draft" },
  { href: "/intel", label: "Intelligence", icon: "intel" },
  { href: "/districts", label: "Districts", icon: "map", feature: "districts" },
  { href: "/issues", label: "Issues", icon: "flag", feature: "issues" },
  { href: "/knowledge", label: "Knowledge base", icon: "kb" },
  { href: "/sources", label: "Sources", icon: "src", perm: "system.admin" },
  { href: "/audit", label: "Audit log", icon: "audit", perm: "audit.view" },
  { href: "/users", label: "Users", icon: "users", perm: "users" },
  { href: "/usage", label: "Usage", icon: "intel", perm: "system.admin" },
  { href: "/settings", label: "Settings", icon: "cog", perm: "system.admin" },
];

/** Auth guard + app chrome. `perm` hides a page from roles without it (the API enforces it too). */
export default function Shell({ title, subtitle, perm, children }:
  { title: string; subtitle?: string; perm?: Permission | "users"; children: React.ReactNode }) {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const features = useLoad(() => api<Features>("/features").catch(() => ({} as Features)));  // fails open: the server enforces anyway

  useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);

  if (loading || !user) return <Spinner label="Checking session…" />;
  const has = (p?: Permission | "users") => !p || (p === "users" ? canManageUsers(user) : can(user, p));
  const allowed = has(perm);

  return (
    <div className="min-h-screen lg:flex">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2">Skip to content</a>
      <aside className="bg-navy text-white lg:sticky lg:top-0 lg:h-screen lg:w-64 lg:shrink-0">
        <div className="flex items-center gap-3 border-b-4 border-saffron px-5 py-4">
          <span aria-hidden className="grid h-9 w-9 place-items-center rounded-lg bg-white/15 text-lg font-bold">J</span>
          <div>
            <p className="text-lg font-bold leading-tight tracking-wide">JanVaani AI</p>
            <p className="text-xs text-blue-100">IPRD Uttarakhand</p>
          </div>
        </div>
        <nav aria-label="Main" className="flex gap-1 overflow-x-auto p-2 lg:flex-col lg:p-3">
          {NAV.filter((n) => has(n.perm) && (!n.feature || features.data?.[n.feature] !== false)).map((n) => {
            const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
            return (
              <Link key={n.href} href={n.href} aria-current={active ? "page" : undefined}
                className={`flex items-center gap-2.5 whitespace-nowrap rounded-lg px-3 py-2 text-sm transition ${active ? "bg-white/15 font-semibold" : "text-blue-50 hover:bg-white/10"}`}>
                <Icon name={n.icon} />{n.label}
              </Link>
            );
          })}
        </nav>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-2 border-b border-line bg-white/95 px-4 py-3 backdrop-blur lg:px-8">
          <div>
            <h1 className="text-xl font-semibold text-navy">{title}</h1>
            {subtitle && <p className="text-xs text-muted">{subtitle}</p>}
          </div>
          <div className="flex items-center gap-3 text-sm">
            <span className="hidden sm:inline"><strong>{user.full_name}</strong> · <span className="text-muted">{ROLE_LABEL[user.role]}</span></span>
            <Link href="/profile" className="whitespace-nowrap rounded-lg border border-line px-3 py-1.5 hover:bg-paper">My account</Link>
            <button onClick={async () => { await logout(); router.replace("/login"); }} className="whitespace-nowrap rounded-lg border border-line px-3 py-1.5 hover:bg-paper">Sign out</button>
          </div>
        </header>
        <main id="main" className="mx-auto max-w-7xl space-y-5 p-4 lg:p-8">
          {allowed ? children : <p role="alert" className="rounded-md border border-red-300 bg-red-50 p-4 text-sm text-red-800">You do not have permission to view this page.</p>}
        </main>
      </div>
    </div>
  );
}
