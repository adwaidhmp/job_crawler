import { Bookmark, BookmarkCheck, Check, ExternalLink, EyeOff, Plus } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { useJobActions } from "../hooks/useJobActions";
import type { Job } from "../types/api";
import { APPLICATION, EMPLOYMENT, WORK_MODE, ago, dateTime, experience, safeUrl, salary } from "../utils/format";
import { ContactLine } from "./Contacts";
import { Score } from "./Match";
import { Badge, Button, buttonClass } from "./ui";

export function CompanyLogo({ job, size = "size-10" }: { job: Pick<Job, "company" | "company_logo">; size?: string }) {
  const [failed, setFailed] = useState(false);
  const url = safeUrl(job.company_logo);
  if (url && !failed) return <img src={url} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setFailed(true)} className={`${size} shrink-0 rounded-lg border bg-white object-contain`} />;
  return <span aria-hidden className={`${size} grid shrink-0 place-items-center rounded-lg bg-raised font-semibold text-ink-2`}>{job.company.trim().charAt(0).toUpperCase()}</span>;
}

/** Facts from the posting. What it does not state is said to be unstated rather than left out. */
export function JobFacts({ job }: { job: Job }) {
  const facts: [string, string | null][] = [
    ["Location", job.location], ["Work mode", job.work_mode && WORK_MODE[job.work_mode]], ["Experience", experience(job)],
    ["Employment", job.employment_type && EMPLOYMENT[job.employment_type]], ["Salary", salary(job)],
  ];
  return (
    <dl className="flex flex-wrap gap-x-5 gap-y-1 text-[0.8125rem]">
      {facts.map(([label, value]) => (
        <div key={label} className="flex min-w-0 gap-1.5"><dt className="text-ink-3">{label}</dt><dd className={`line-clamp-1 ${value ? "text-ink" : "text-ink-3 italic"}`} title={value ?? undefined}>{value ?? "not stated"}</dd></div>
      ))}
    </dl>
  );
}

export function SkillList({ matched, missing, limit = 6 }: { matched: string[]; missing: string[]; limit?: number }) {
  const group = (label: string, items: string[], tone: "good" | "neutral", icon: ReactNode) => items.length > 0 && (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-ink-3">{label}</span>
      {items.slice(0, limit).map((s) => <Badge key={s} tone={tone}>{icon}{s}</Badge>)}
      {items.length > limit && <span className="text-ink-3">+{items.length - limit}</span>}
    </div>
  );
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-1.5 text-[0.8125rem]">
      {group("You have", matched, "good", <Check className="size-3" aria-hidden />)}
      {group("Not in your profile", missing, "neutral", <Plus className="size-3" aria-hidden />)}
    </div>
  );
}

/** A tick for “I applied”. Later stages stay ticked, and are changed on the Applications page so that they are not lost by a click. */
function AppliedTick({ job, track, undoApplied }: { job: Job } & Pick<ReturnType<typeof useJobActions>, "track" | "undoApplied">) {
  const later = ["interview", "offer", "rejected"].includes(job.application_status ?? "");
  const marking = track.isPending && track.variables === "applied";
  const checked = marking || (!undoApplied.isPending && (later || job.application_status === "applied"));
  return (
    <label title={later ? "Change this on the Applications page" : undefined} className={`inline-flex min-h-8 items-center gap-1.5 rounded-lg px-2.5 text-[0.8125rem] font-medium select-none ${checked ? "text-good" : "text-ink-2"} ${later ? "" : "cursor-pointer hover:bg-raised hover:text-ink"}`}>
      <input type="checkbox" className="size-4 accent-(--accent)" aria-label={`Applied to ${job.title}`} checked={checked} disabled={later || track.isPending || undoApplied.isPending}
        onChange={(e) => (e.target.checked ? track.mutate("applied") : undoApplied.mutate())} />Applied
    </label>
  );
}

export function JobCard({ job }: { job: Job }) {
  const { toggleSave, track, undoApplied } = useJobActions(job);
  const link = `/jobs/${job.id}${job.match ? `?profile=${job.match.profile_id}` : ""}`;
  return (
    <article className="panel p-4 sm:p-5" aria-labelledby={`job-${job.id}`}>
      <div className="flex items-start gap-3.5">
        <CompanyLogo job={job} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h3 id={`job-${job.id}`} className="font-semibold"><Link to={link} className="hover:text-accent hover:underline">{job.title}</Link></h3>
            {job.is_new && <Badge tone="accent">New</Badge>}
            {job.status === "expired" && <Badge tone="bad">Closed</Badge>}
            {job.application_status && <Badge>{APPLICATION[job.application_status]}</Badge>}
          </div>
          <p className="text-sm text-ink-2">{job.company}</p>
        </div>
        {job.match && <div className="text-right"><Score match={job.match} /></div>}
      </div>
      <div className="mt-3.5 space-y-2.5">
        <JobFacts job={job} />
        {job.match && <SkillList matched={job.match.matched_skills} missing={job.match.missing_skills} />}
        {job.match && <p className="max-w-[80ch] text-sm text-ink-2"><span className="font-medium text-ink">{job.match.method === "ai" ? "AI summary: " : "Summary: "}</span>{job.match.explanation}</p>}
        <ContactLine job={job} />
      </div>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-3 border-t pt-3.5">
        <p className="text-[0.8125rem] text-ink-3">
          {job.posted_at ? <time dateTime={job.posted_at} title={dateTime(job.posted_at)}>Posted {ago(job.posted_at)}</time> : "Posting date not stated"}{" on "}
          {job.sources.map((s, i) => <span key={s.url}>{i > 0 && ", "}<a href={safeUrl(s.url)} target="_blank" rel="noopener" className="text-ink-2 underline hover:text-ink">{s.source_name}</a></span>)}
        </p>
        <div className="flex flex-wrap items-center gap-1.5">
          <Button size="sm" variant="ghost" icon={EyeOff} loading={track.isPending && track.variables === "not_interested"} onClick={() => track.mutate("not_interested")} aria-label={`Not interested in ${job.title}`}>Hide</Button>
          <Button size="sm" variant="ghost" icon={job.is_saved ? BookmarkCheck : Bookmark} aria-pressed={job.is_saved} loading={toggleSave.isPending} onClick={() => toggleSave.mutate()}>{job.is_saved ? "Saved" : "Save"}</Button>
          <AppliedTick job={job} track={track} undoApplied={undoApplied} />
          <a href={safeUrl(job.apply_url)} target="_blank" rel="noopener" className={buttonClass("primary", "sm")}>Apply on site<ExternalLink className="size-3.5" aria-hidden /></a>
        </div>
      </div>
    </article>
  );
}
