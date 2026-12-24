import { Bookmark, BriefcaseBusiness, ClipboardList, Link2, LogOut, Search, Settings, Waypoints, type LucideIcon } from "lucide-react";
import { Link, NavLink, Outlet } from "react-router";
import { Avatar } from "../components/Avatar";
import { NotificationsMenu } from "../components/NotificationsMenu";
import { ThemeToggle } from "../components/ThemeToggle";
import { useAuth } from "../contexts/AuthContext";

const NAV: { to: string; label: string; short: string; icon: LucideIcon }[] = [
  { to: "/", label: "Search", short: "Search", icon: Search }, { to: "/crawl", label: "Crawl a page", short: "Crawl", icon: Link2 },
  { to: "/jobs", label: "All matches", short: "Matches", icon: BriefcaseBusiness },
  { to: "/applications", label: "Applications", short: "Applied", icon: ClipboardList }, { to: "/profiles", label: "Saved searches", short: "Saved", icon: Bookmark },
  { to: "/sources", label: "Sources", short: "Sources", icon: Waypoints }, { to: "/settings", label: "Settings", short: "Settings", icon: Settings },
];

export const Logo = () => <span className="flex items-center gap-2 font-semibold tracking-tight"><img src="/icon.svg" alt="" className="size-6" />JobHunter AI</span>;

export function AppLayout() {
  const { user, signOut } = useAuth();
  const name = user?.name || user?.email || "";
  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[14rem_minmax(0,1fr)]">
      <a href="#main" className="sr-only z-50 rounded-lg bg-ink px-3 py-2 text-bg focus:not-sr-only focus:fixed focus:top-3 focus:left-3">Skip to content</a>
      <aside className="sticky top-0 hidden h-dvh flex-col border-r bg-surface p-3 lg:flex">
        <div className="px-2 py-2.5"><Logo /></div>
        <nav aria-label="Main" className="mt-3 flex-1 space-y-0.5">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => `flex min-h-9 items-center gap-2.5 rounded-lg px-2.5 text-sm font-medium ${isActive ? "bg-raised text-ink" : "text-ink-2 hover:bg-raised hover:text-ink"}`}><Icon className="size-4" aria-hidden />{label}</NavLink>
          ))}
        </nav>
        <div className="flex items-center gap-1 border-t pt-3"><NavLink to="/profile" title="My profile" className={({ isActive }) => `flex min-w-0 flex-1 items-center gap-2.5 rounded-lg p-1.5 hover:bg-raised ${isActive ? "bg-raised" : ""}`}>
            <Avatar name={name} /><span className="min-w-0"><span className="block truncate text-sm font-medium">{name}</span><span className="block text-xs text-ink-2">My profile</span></span></NavLink>
          <button type="button" onClick={() => void signOut()} aria-label="Sign out" title="Sign out" className="grid size-9 place-items-center rounded-lg text-ink-2 hover:bg-raised hover:text-ink"><LogOut className="size-4" aria-hidden /></button></div>
      </aside>
      <div className="min-w-0 pb-20 lg:pb-0">
        <div className="sticky top-0 z-20 flex h-14 items-center justify-between border-b bg-bg px-4 sm:px-6 lg:justify-end lg:px-8"><div className="lg:hidden"><Logo /></div><div className="flex items-center gap-1"><ThemeToggle /><NotificationsMenu />
          <Link to="/profile" aria-label="My profile" className="grid size-10 place-items-center rounded-lg hover:bg-raised lg:hidden"><Avatar name={name} /></Link></div></div>
        <main id="main" tabIndex={-1} className="mx-auto max-w-5xl px-4 py-6 outline-none sm:px-6 lg:px-8 lg:py-8"><Outlet /></main>
      </div>
      <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-20 grid grid-cols-7 border-t bg-surface pb-[env(safe-area-inset-bottom)] lg:hidden">
        {NAV.map(({ to, short, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => `flex min-h-14 flex-col items-center justify-center gap-1 text-[0.6875rem] font-medium ${isActive ? "text-accent" : "text-ink-2"}`}><Icon className="size-[1.125rem]" aria-hidden />{short}</NavLink>
        ))}
      </nav>
    </div>
  );
}
