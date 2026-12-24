import { useQuery } from "@tanstack/react-query";
import { SearchX, SlidersHorizontal } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { useList } from "../hooks/useList";
import { api } from "../services/api";
import type { SortKey } from "../types/api";
import { EMPLOYMENT, WORK_MODE, plural } from "../utils/format";
import { isSearching } from "./Contacts";
import { JobCard } from "./JobCard";
import { ShowMore } from "./ShowMore";
import { Button, Choices, EmptyState, ErrorState, Field, Skeleton } from "./ui";

const SORT: Record<SortKey, string> = { match: "Highest match", newest: "Newest", experience: "Least experience required", salary: "Highest salary", company: "Company name" };
const SCORE = { "60": "Relevant (60% and up)", "75": "Strong (75% and up)", "90": "Excellent (90% and up)", "0": "All jobs" };
const FILTERS = ["q", "min_score", "max_experience", "location", "work_mode", "employment_type", "company", "source", "min_salary_usd", "posted_within_days", "new_only", "saved_only"];

/** A text box that updates the URL shortly after typing stops, and follows it on back/forward. */
function LazyInput({ value, onCommit, ...rest }: { value: string; onCommit: (value: string) => void } & Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "onChange">) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    if (text === value) return;
    const timer = window.setTimeout(() => onCommit(text), 400);
    return () => window.clearTimeout(timer);
  }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  return <input {...rest} value={text} onChange={(e) => setText(e.target.value)} />;
}

export function JobResults({ searchId, running = false, defaultScore = "60" }: { searchId?: number; running?: boolean; defaultScore?: "60" | "0" }) {
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState(false);
  const all = (key: string) => params.getAll(key);
  const one = (key: string) => params.get(key) ?? "";
  const score = params.get("min_score") ?? defaultScore;
  const sort = (params.get("sort") ?? "match") as SortKey;

  function set(key: string, value: string | string[] | null) {
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      next.delete(key);
      for (const v of Array.isArray(value) ? value : [value]) if (v) next.append(key, v);
      return next;
    }, { replace: true });
  }
  const clear = () => setParams((previous) => { const next = new URLSearchParams(previous); FILTERS.forEach((k) => next.delete(k)); return next; });

  const request = {
    ...Object.fromEntries(FILTERS.filter((k) => !["min_score", "work_mode", "employment_type", "source"].includes(k)).map((k) => [k, one(k)])),
    min_score: score === "0" ? null : score, work_mode: all("work_mode"), employment_type: all("employment_type"), source: all("source"), sort,
  };
  const results = useList({
    queryKey: ["jobs", searchId === undefined ? "all" : "search", searchId, request],
    load: (cursor) => (searchId === undefined ? api.jobs({ ...request, cursor }) : api.searchResults(searchId, { ...request, cursor })),
    keepPrevious: true, refetchEvery: (items) => (items.some(isSearching) ? 5000 : false),
  });
  const sources = useQuery({ queryKey: ["sources"], queryFn: api.sources, staleTime: 60_000 });
  const active = FILTERS.filter((k) => params.has(k)).length;
  const sourceOptions = Object.fromEntries((sources.data ?? []).filter((s) => s.available || all("source").includes(s.key)).map((s) => [s.key, s.name]));

  return (
    <section aria-label="Jobs">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 className="mr-auto font-semibold" aria-live="polite">{results.first ? plural(results.first.total, "job") : "Jobs"}</h2>
        <select aria-label="Match" className="field w-auto" value={score} onChange={(e) => set("min_score", e.target.value === defaultScore ? null : e.target.value)}>{["60", "75", "90", "0"].map((k) => <option key={k} value={k}>{SCORE[k as keyof typeof SCORE]}</option>)}</select>
        <select aria-label="Sort by" className="field w-auto" value={sort} onChange={(e) => set("sort", e.target.value === "match" ? null : e.target.value)}>{Object.entries(SORT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <Button icon={SlidersHorizontal} aria-expanded={open} aria-controls="job-filters" onClick={() => setOpen(!open)}>Filters{active > 0 && ` (${active})`}</Button>
      </div>
      <div id="job-filters" hidden={!open} className="panel mb-3 p-4 sm:p-5">
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          <Field label="Keyword">{(p) => <LazyInput {...p} type="search" className="field" value={one("q")} onCommit={(v) => set("q", v)} placeholder="Title, company or description" />}</Field>
          <Field label="Company">{(p) => <><LazyInput {...p} className="field" list="companies" value={one("company")} onCommit={(v) => set("company", v)} /><datalist id="companies">{results.first?.companies.map((c) => <option key={c} value={c} />)}</datalist></>}</Field>
          <Field label="Location">{(p) => <LazyInput {...p} className="field" value={one("location")} onCommit={(v) => set("location", v)} placeholder="Bengaluru" />}</Field>
          <Field label="Experience required" hint="Jobs that don’t state it are included.">
            {(p) => <select {...p} className="field" value={one("max_experience")} onChange={(e) => set("max_experience", e.target.value)}><option value="">Any</option>{[0, 1, 2, 3, 5, 8].map((y) => <option key={y} value={y}>{y === 0 ? "No experience" : `Up to ${plural(y, "year")}`}</option>)}</select>}
          </Field>
          <Field label="Date posted">{(p) => <select {...p} className="field" value={one("posted_within_days")} onChange={(e) => set("posted_within_days", e.target.value)}><option value="">Any time</option><option value="1">Last 24 hours</option><option value="7">Last week</option><option value="30">Last month</option></select>}</Field>
          <Field label="Minimum salary (US$ per year)" hint="Converted approximately. Only jobs that state a salary.">{(p) => <LazyInput {...p} type="number" min={0} className="field" value={one("min_salary_usd")} onCommit={(v) => set("min_salary_usd", v)} />}</Field>
          <Choices label="Work mode" options={{ ...WORK_MODE, unknown: "Not stated" } as Record<string, string>} value={all("work_mode")} onChange={(v) => set("work_mode", v)} />
          <Choices label="Employment type" options={EMPLOYMENT} value={all("employment_type") as (keyof typeof EMPLOYMENT)[]} onChange={(v) => set("employment_type", v)} />
          <Choices label="Show only" options={{ ...(searchId !== undefined ? { new_only: "New jobs" } : {}), saved_only: "Saved jobs" } as Record<string, string>} value={["new_only", "saved_only"].filter((k) => params.has(k))}
            onChange={(v) => setParams((prev) => { const next = new URLSearchParams(prev); for (const k of ["new_only", "saved_only"]) next.delete(k); v.forEach((k) => next.set(k, "true")); return next; }, { replace: true })} />
          <div className="sm:col-span-2 xl:col-span-3"><Choices label="Source" options={sourceOptions} value={all("source")} onChange={(v) => set("source", v)} /></div>
        </div>
        {active > 0 && <Button size="sm" className="mt-4" onClick={clear}>Clear filters</Button>}
      </div>
      {results.isPending ? <ResultsSkeleton /> : results.failed ? <ErrorState error={results.error!} onRetry={() => void results.refetch()} /> : results.items.length === 0 ? (
        running ? <ResultsSkeleton label="Matching jobs will appear here as sources answer." /> : (
          <EmptyState icon={SearchX} title={active > 0 ? "No jobs match these filters" : score === "0" ? "No jobs found" : "No relevant jobs yet"}
            action={active > 0 ? <Button onClick={clear}>Clear filters</Button> : score !== "0" && <Button onClick={() => set("min_score", "0")}>Show all jobs, including low matches</Button>}>
            {active === 0 && score !== "0" && "No job reached a 60% match. Lower matches may still be worth a look."}
          </EmptyState>)
      ) : (
        <>
          <div className={`space-y-3 transition-opacity ${results.isPlaceholderData ? "opacity-60" : ""}`}>{results.items.map((job) => <JobCard key={job.id} job={job} />)}</div>
          <ShowMore list={results} />
        </>
      )}
    </section>
  );
}

function ResultsSkeleton({ label = "Loading jobs" }: { label?: string }) {
  return (
    <div role="status">
      <p className="mb-3 text-sm text-ink-2">{label}</p>
      <div className="space-y-3" aria-hidden>
        {[0, 1, 2].map((i) => <div key={i} className="panel space-y-3 p-5"><div className="flex gap-3.5"><Skeleton className="size-10" /><div className="flex-1 space-y-2"><Skeleton className="h-4 w-1/2" /><Skeleton className="h-3 w-1/4" /></div><Skeleton className="h-8 w-14" /></div><Skeleton className="h-3 w-4/5" /><Skeleton className="h-3 w-3/5" /></div>)}
      </div>
    </div>
  );
}
