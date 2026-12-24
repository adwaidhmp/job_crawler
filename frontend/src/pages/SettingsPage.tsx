import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { ConnectedApps } from "../components/ConnectedApps";
import { Button, PageHeader, buttonClass } from "../components/ui";
import { useAuth } from "../contexts/AuthContext";
import { useTheme, type Theme } from "../contexts/ThemeContext";
import { useToast } from "../contexts/ToastContext";
import { api } from "../services/api";
import type { NotificationType } from "../types/api";

const TYPES: [NotificationType, string, string][] = [
  ["high_match", "High-match jobs", "A scheduled search finds a new job with a strong or excellent match."], ["new_match", "Other matching jobs", "A scheduled search finds a new job with a potential match."],
  ["saved_search", "Saved search summary", "One summary per scheduled search that finds something new."], ["expiring", "Jobs closing soon", "A job you saved or are interested in closes within three days."],
  ["search_failed", "Failed searches", "A scheduled search could not be completed."],
];

export function SettingsPage() {
  const { user, setUser, signOut } = useAuth();
  const { theme, setTheme } = useTheme();
  const toast = useToast();
  const config = useQuery({ queryKey: ["config"], queryFn: api.config });
  const save = useMutation({ mutationFn: api.setPreferences, onSuccess: setUser, onError: (e) => toast(e.message, "error") });
  if (!user) return null;
  return (
    <>
      <PageHeader title="Settings" />
      <div className="space-y-6">
        <section className="panel p-5"><h2 className="font-semibold">Notifications</h2><p className="mt-0.5 text-sm text-ink-2">Shown in the app, under the bell.</p>
          <ul className="mt-3">{TYPES.map(([key, label, hint]) => (
            <li key={key} className="not-first:border-t"><label className="flex items-start gap-3 py-3"><input type="checkbox" className="mt-1 size-4 accent-(--accent)" checked={user.notification_preferences[key]} disabled={save.isPending} onChange={(e) => save.mutate({ [key]: e.target.checked })} />
              <span><span className="block text-sm font-medium">{label}</span><span className="block text-[0.8125rem] text-ink-2">{hint}</span></span></label></li>))}</ul></section>
        <section className="panel p-5"><label htmlFor="theme" className="block font-semibold">Appearance</label>
          <select id="theme" className="field mt-3 max-w-60" value={theme} onChange={(e) => setTheme(e.target.value as Theme)}><option value="system">Same as my device</option><option value="light">Light</option><option value="dark">Dark</option></select></section>
        <section className="panel p-5"><h2 className="font-semibold">Matching</h2>
          <p className="mt-1 max-w-[70ch] text-sm text-ink-2">{config.data ? (config.data.ai_enabled ? `AI analysis is on (${config.data.ai_model}), for up to ${config.data.ai_max_jobs_per_search} of the best matches in each search.` : "AI analysis is off, so jobs are ranked with rules. To turn it on, set OPENAI_API_KEY on the server.") : "Loading"}</p></section>
        <ConnectedApps />
        <section className="panel flex flex-wrap items-center justify-between gap-3 p-5"><div><h2 className="font-semibold">Account</h2><p className="text-sm text-ink-2">{user.email}</p></div><div className="flex gap-2"><Link to="/profile" className={buttonClass()}>My profile</Link><Button onClick={() => void signOut()}>Sign out</Button></div></section>
      </div>
    </>
  );
}
