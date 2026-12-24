import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Search, UserRound } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router";
import { ApiError, api } from "../services/api";
import type { AccountProfile, Criteria, ExperienceLevel } from "../types/api";
import { CURRENCIES, EMPLOYMENT, EXPERIENCE, WORK_MODE, plural } from "../utils/format";
import { TagInput } from "./TagInput";
import { Button, Choices, Field } from "./ui";

export const EMPTY: Criteria = {
  role: "", experience: "0-1", skills: [], locations: ["India"], work_modes: [], employment_types: [], expected_salary: null, salary_currency: "INR",
  posted_within_days: null, industries: [], excluded_companies: [],
};
const POSTED = { "": "Any time", "1": "Last 24 hours", "3": "Last 3 days", "7": "Last week", "14": "Last 2 weeks", "30": "Last month" };

export function validate(criteria: Criteria): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!/\p{L}/u.test(criteria.role)) errors.role = "Enter the job role you want, for example Python Backend Developer.";
  if (criteria.expected_salary !== null && !(criteria.expected_salary > 0)) errors.expected_salary = "Enter an amount greater than zero.";
  return errors;
}

/** The criteria without extra keys (such as a search's name) that the API would not expect. */
export function pickCriteria(source: Criteria): Criteria {
  return Object.fromEntries((Object.keys(EMPTY) as (keyof Criteria)[]).map((k) => [k, source[k] ?? EMPTY[k]])) as unknown as Criteria;
}

/** The part of a search that the user's profile answers. Anything the profile leaves open is not included. */
export function fromProfile(profile: AccountProfile): Partial<Criteria> {
  const { role, experience, skills, locations, work_modes, employment_types } = profile;
  const known = { role, experience, skills, locations, work_modes, employment_types };
  return Object.fromEntries(Object.entries(known).filter(([, value]) => value?.length)) as Partial<Criteria>;
}

/** Skills are chosen in the profile only. A search keeps its own until the profile has some. */
export const withProfileSkills = (criteria: Criteria, profile?: AccountProfile): Criteria => (profile?.skills.length ? { ...criteria, skills: profile.skills } : criteria);

const optionalCount = (c: Criteria) => [c.work_modes.length, c.employment_types.length, c.expected_salary, c.posted_within_days, c.industries.length, c.excluded_companies.length].filter(Boolean).length;

interface Props { initial?: Criteria; submitLabel?: string; busy?: boolean; error?: Error | null; onSubmit: (criteria: Criteria) => void; extra?: ReactNode }

export function SearchForm({ initial = EMPTY, submitLabel = "Start job discovery", busy, error, onSubmit, extra }: Props) {
  const [form, setForm] = useState<Criteria>(() => pickCriteria(initial));
  const [touched, setTouched] = useState(false);
  const { data: profile, isPending } = useQuery({ queryKey: ["account-profile"], queryFn: api.accountProfile, staleTime: 60_000 });
  const { skills: _skills, ...own } = profile ? fromProfile(profile) : {};
  const { skills } = withProfileSkills(form, profile);
  const [more, setMore] = useState(optionalCount(form) > 0);
  const set = <K extends keyof Criteria>(key: K, value: Criteria[K]) => setForm((f) => ({ ...f, [key]: value }));
  const server = error instanceof ApiError ? error.fields : {};
  const errors: Record<string, string> = { ...server, ...(touched ? validate(form) : {}) };

  function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    const problems = validate(form);
    if (problems.expected_salary) setMore(true);
    if (Object.keys(problems).length === 0) onSubmit({ ...form, skills, role: form.role.trim() });
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-5">
      <div className="grid gap-5 sm:grid-cols-[minmax(0,1fr)_12rem]">
        <Field label="Job role" error={errors.role}>
          {(p) => <input {...p} className="field" value={form.role} maxLength={120} onChange={(e) => set("role", e.target.value)} placeholder="Python Backend Developer" required />}
        </Field>
        <Field label="Years of experience" error={errors.experience}>
          {(p) => <select {...p} className="field" value={form.experience} onChange={(e) => set("experience", e.target.value as ExperienceLevel)}>{Object.entries(EXPERIENCE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}
        </Field>
      </div>
      <Field label="Preferred locations" optional error={errors.locations}>
        {(p) => <TagInput {...p} max={10} value={form.locations} onChange={(v) => set("locations", v)} placeholder="Any city or country" suggestions={["India", "Remote Worldwide", "Worldwide"]} />}
      </Field>
      {!isPending && (
        <p className="text-sm text-ink-2">
          {profile?.skills.length ? `Jobs are matched with the ${plural(skills.length, "skill")} in your profile. ` : skills.length ? `Jobs are matched with the ${plural(skills.length, "skill")} this search already has. ` : "Add your skills to see which jobs fit you best. "}
          <Link to="/profile" className="font-medium text-accent hover:underline">{profile?.skills.length ? "Change skills" : "Add skills in My profile"}</Link>
        </p>
      )}
      <div>
        <button type="button" aria-expanded={more} aria-controls="more-options" onClick={() => setMore(!more)} className="inline-flex min-h-8 items-center gap-1 text-sm font-medium text-ink-2 hover:text-ink">
          <ChevronDown className={`size-4 transition-transform ${more ? "rotate-180" : ""}`} aria-hidden />More options{optionalCount(form) > 0 && ` (${optionalCount(form)} set)`}
        </button>
        <div id="more-options" hidden={!more} className="mt-4">
          <div className="grid gap-5 lg:grid-cols-2">
            <Choices label="Work mode" options={WORK_MODE} value={form.work_modes} onChange={(v) => set("work_modes", v)} />
            <Choices label="Employment type" options={EMPLOYMENT} value={form.employment_types} onChange={(v) => set("employment_types", v)} />
            <Field label="Expected salary per year" optional error={errors.expected_salary}>
              {(p) => (
                <div className="flex gap-2">
                  <input {...p} type="number" min={1} inputMode="numeric" className="field" value={form.expected_salary ?? ""} onChange={(e) => set("expected_salary", e.target.value === "" ? null : Math.round(Number(e.target.value)))} placeholder="600000" />
                  <select aria-label="Currency" className="field w-24" value={form.salary_currency} onChange={(e) => set("salary_currency", e.target.value)}>{CURRENCIES.map((c) => <option key={c}>{c}</option>)}</select>
                </div>
              )}
            </Field>
            <Field label="Date posted">
              {(p) => <select {...p} className="field" value={form.posted_within_days ?? ""} onChange={(e) => set("posted_within_days", e.target.value ? Number(e.target.value) : null)}>{Object.entries(POSTED).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}
            </Field>
            <Field label="Preferred industries" optional error={errors.industries}>{(p) => <TagInput {...p} max={10} value={form.industries} onChange={(v) => set("industries", v)} placeholder="Fintech, Healthcare" />}</Field>
            <Field label="Companies to exclude" optional error={errors.excluded_companies}>{(p) => <TagInput {...p} max={50} value={form.excluded_companies} onChange={(v) => set("excluded_companies", v)} placeholder="Company name" />}</Field>
          </div>
        </div>
      </div>
      {error && <p role="alert" className="rounded-lg bg-bad-soft px-3 py-2 text-sm text-bad">{error.message}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" loading={busy} disabled={isPending} icon={Search}>{submitLabel}</Button>
        {Object.keys(own).length > 0 && <Button variant="ghost" icon={UserRound} onClick={() => setForm((f) => ({ ...f, ...own }))}>Fill from my profile</Button>}
        {extra}
      </div>
    </form>
  );
}
