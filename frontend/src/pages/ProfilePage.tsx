import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { Avatar } from "../components/Avatar";
import { PasswordForm } from "../components/PasswordForm";
import { EMPTY, fromProfile } from "../components/SearchForm";
import { ResumePanel } from "../components/ResumePanel";
import { SkillPicker } from "../components/SkillPicker";
import { TagInput } from "../components/TagInput";
import { Button, Choices, ErrorState, Field, PageHeader, Skeleton } from "../components/ui";
import { useAuth } from "../contexts/AuthContext";
import { useToast } from "../contexts/ToastContext";
import { ApiError, api } from "../services/api";
import type { AccountProfile, ExperienceLevel, User } from "../types/api";
import { EMPLOYMENT, EXPERIENCE, WORK_MODE, plural } from "../utils/format";

type TextKey = "name" | "contact_email" | "phone" | "city" | "linkedin_url" | "github_url" | "portfolio_url";
const DETAILS: { key: TextKey; label: string; type: string; autoComplete: string; placeholder?: string; max: number }[] = [
  { key: "name", label: "Name", type: "text", autoComplete: "name", max: 120 },
  { key: "contact_email", label: "Contact email", type: "email", autoComplete: "email", placeholder: "you@example.com", max: 320 },
  { key: "phone", label: "Phone", type: "tel", autoComplete: "tel", placeholder: "+91 98765 43210", max: 30 },
  { key: "city", label: "Where you live", type: "text", autoComplete: "address-level2", placeholder: "Kochi, Kerala", max: 120 },
  { key: "linkedin_url", label: "LinkedIn", type: "url", autoComplete: "off", placeholder: "linkedin.com/in/yourname", max: 300 },
  { key: "github_url", label: "GitHub", type: "url", autoComplete: "off", placeholder: "github.com/yourname", max: 300 },
  { key: "portfolio_url", label: "Portfolio or website", type: "url", autoComplete: "url", placeholder: "yourname.dev", max: 300 },
];

export function ProfilePage() {
  const { user } = useAuth();
  const profile = useQuery({ queryKey: ["account-profile"], queryFn: api.accountProfile });
  if (!user) return null;
  return (
    <>
      <PageHeader title="My profile" description="Save the job you want once, then fill in any search from it. Only you can see this page." />
      {profile.isError ? <ErrorState error={profile.error} onRetry={() => void profile.refetch()} />
        : !profile.data ? <div role="status" aria-label="Loading"><Skeleton className="h-96" /></div>
        : <div className="space-y-6"><ProfileForm initial={profile.data} user={user} /><ResumePanel /><PasswordForm login={user.email} /></div>}
    </>
  );
}

function ProfileForm({ initial, user }: { initial: AccountProfile; user: User }) {
  const { setUser } = useAuth();
  const toast = useToast();
  const client = useQueryClient();
  const navigate = useNavigate();
  const latest = useQuery({ queryKey: ["searches", 1], queryFn: () => api.searches(1) });
  const used = latest.data?.[0]?.criteria.skills ?? [];
  const [saved, setSaved] = useState(initial);
  const [form, setForm] = useState(initial);
  const changed = JSON.stringify(form) !== JSON.stringify(saved);
  const set = <K extends keyof AccountProfile>(key: K, value: AccountProfile[K]) => setForm((f) => ({ ...f, [key]: value }));
  const save = useMutation({
    mutationFn: () => api.saveAccountProfile(form),
    onSuccess: (profile) => {
      setSaved(profile);
      setForm(profile);
      client.setQueryData(["account-profile"], profile);
      setUser({ ...user, name: profile.name });
      toast("Profile saved.");
    },
  });
  const search = useMutation({
    mutationFn: () => api.startSearch({ criteria: { ...EMPTY, locations: [], ...fromProfile(saved) } }),
    onSuccess: (started) => {
      client.setQueryData(["search", started.id], started);
      void client.invalidateQueries({ queryKey: ["searches"] });
      void navigate(`/searches/${started.id}`);
    },
  });
  const errors = save.error instanceof ApiError ? save.error.fields : {};
  const problem = save.error ?? search.error;
  function submit(event: FormEvent) {
    event.preventDefault();
    search.reset();
    save.mutate();
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-6">
      <section className="panel p-5">
        <div className="flex items-center gap-3.5">
          <Avatar name={form.name || user.email} className="size-12 text-lg" />
          <div className="min-w-0"><h2 className="truncate font-semibold">{form.name || user.email}</h2><p className="truncate text-sm text-ink-2">You sign in as {user.email}</p></div>
        </div>
        <div className="mt-5 grid items-start gap-5 sm:grid-cols-2">
          {DETAILS.map(({ key, label, max, ...input }) => (
            <Field key={key} label={label} optional={key !== "name"} error={errors[key]}>
              {(p) => <input {...p} {...input} className="field" autoCapitalize={input.type === "text" ? undefined : "none"} maxLength={max} value={form[key] ?? ""} onChange={(e) => set(key, e.target.value)} />}
            </Field>
          ))}
        </div>
      </section>
      <section className="panel p-5">
        <h2 className="font-semibold">The job you want</h2>
        <p className="mt-0.5 text-sm text-ink-2">Every new search uses your skills. The rest can fill in a search with one click. Searches you already saved stay as they are.</p>
        <div className="mt-4 grid items-start gap-5 sm:grid-cols-2">
          <Field label="Job role" error={errors.role}>{(p) => <input {...p} className="field" value={form.role} maxLength={120} onChange={(e) => set("role", e.target.value)} placeholder="Python Backend Developer" />}</Field>
          <Field label="Years of experience" error={errors.experience}>
            {(p) => <select {...p} className="field" value={form.experience ?? ""} onChange={(e) => set("experience", (e.target.value || null) as ExperienceLevel | null)}><option value="">Not set</option>{Object.entries(EXPERIENCE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}
          </Field>
          <div>
            <Field label="Skills" hint="Choose as many as you like. If one is missing, type it and press Enter." error={errors.skills}>{(p) => <SkillPicker {...p} value={form.skills} onChange={(v) => set("skills", v)} />}</Field>
            {form.skills.length === 0 && used.length > 0 && <button type="button" onClick={() => set("skills", used)} className="mt-1.5 text-[0.8125rem] font-medium text-accent hover:underline">Add the {plural(used.length, "skill")} from your last search</button>}
          </div>
          <Field label="Preferred locations" error={errors.locations}>{(p) => <TagInput {...p} max={10} value={form.locations} onChange={(v) => set("locations", v)} placeholder="Any city or country" suggestions={["India", "Remote Worldwide", "Worldwide"]} />}</Field>
          <Choices label="Work mode" options={WORK_MODE} value={form.work_modes} onChange={(v) => set("work_modes", v)} />
          <Choices label="Employment type" options={EMPLOYMENT} value={form.employment_types} onChange={(v) => set("employment_types", v)} />
        </div>
      </section>
      {problem && <p role="alert" className="rounded-lg bg-bad-soft px-3 py-2 text-sm text-bad">{problem.message}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" loading={save.isPending} disabled={!changed}>Save profile</Button>
        {saved.role && saved.experience && <Button icon={Search} loading={search.isPending} disabled={changed} onClick={() => { save.reset(); search.mutate(); }}>Find jobs for me</Button>}
        <span aria-live="polite" className="text-sm text-ink-2">{changed ? "You have unsaved changes." : ""}</span>
      </div>
    </form>
  );
}
