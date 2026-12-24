import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Bookmark, BookmarkCheck, ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { CompanyLogo, JobFacts, SkillList } from "../components/JobCard";
import { ContactPanel, isSearching } from "../components/Contacts";
import { Breakdown, Score, methodText } from "../components/Match";
import { Badge, Button, ErrorState, Skeleton, buttonClass } from "../components/ui";
import { useJobActions } from "../hooks/useJobActions";
import { api } from "../services/api";
import type { ApplicationStatus, JobDetail } from "../types/api";
import { APPLICATION, ago, date, dateTime, safeUrl } from "../utils/format";

/** Plain text from the server, with bullets and headings restored. Never inserted as HTML. */
export function Description({ text }: { text: string }) {
  if (!text) return <p className="text-ink-2">This source did not provide a description. Open the original posting to read it.</p>;
  const blocks: ReactNode[] = [];
  let bullets: string[] = [];
  const flush = () => { if (bullets.length) blocks.push(<ul key={blocks.length} className="my-3 list-disc space-y-1 pl-5">{bullets.map((b, i) => <li key={i}>{b}</li>)}</ul>); bullets = []; };
  for (const line of text.split("\n")) {
    if (line.startsWith("• ")) { bullets.push(line.slice(2)); continue; }
    flush();
    if (!line.trim()) continue;
    const heading = line.length <= 70 && !/[.!?,;]$/.test(line) && /\p{L}/u.test(line);
    blocks.push(heading ? <h3 key={blocks.length} className="mt-5 mb-1 font-semibold first:mt-0">{line}</h3> : <p key={blocks.length} className="my-2">{line}</p>);
  }
  flush();
  return <div className="max-w-[70ch] break-words">{blocks}</div>;
}

function Track({ job }: { job: JobDetail }) {
  const { toggleSave, track } = useJobActions(job);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <a href={safeUrl(job.apply_url)} target="_blank" rel="noopener" className={buttonClass("primary")}>Apply on site<ExternalLink className="size-4" aria-hidden /></a>
      <Button icon={job.is_saved ? BookmarkCheck : Bookmark} aria-pressed={job.is_saved} loading={toggleSave.isPending} onClick={() => toggleSave.mutate()}>{job.is_saved ? "Saved" : "Save"}</Button>
      <select aria-label="Application status" className="field w-auto" value={job.application_status ?? ""} disabled={track.isPending} onChange={(e) => track.mutate(e.target.value as ApplicationStatus)}>
        {!job.application_status && <option value="" disabled>Track this job</option>}
        {Object.entries(APPLICATION).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
    </div>
  );
}

const Skills = ({ label, items }: { label: string; items: string[] }) => items.length > 0 && (
  <div><h3 className="mb-1.5 text-sm font-medium">{label}</h3><div className="flex flex-wrap gap-1.5">{items.map((s) => <Badge key={s}>{s}</Badge>)}</div></div>
);

export function JobPage() {
  const id = Number(useParams().id);
  const [params] = useSearchParams();
  const profile = Number(params.get("profile")) || undefined;
  const navigate = useNavigate();
  const query = useQuery({ queryKey: ["job", id, profile], queryFn: () => api.job(id, profile), refetchInterval: (q) => (q.state.data && isSearching(q.state.data) ? 5000 : false) });
  const back = <button type="button" onClick={() => (window.history.state?.idx > 0 ? navigate(-1) : navigate("/jobs"))} className="mb-4 inline-flex min-h-8 items-center gap-1.5 text-sm text-ink-2 hover:text-ink"><ArrowLeft className="size-4" aria-hidden />Back to jobs</button>;
  if (query.isPending) return <div role="status" aria-label="Loading job">{back}<Skeleton className="mb-3 h-7 w-2/3" /><Skeleton className="mb-6 h-4 w-1/3" /><Skeleton className="h-96" /></div>;
  if (query.isError) return <>{back}<ErrorState error={query.error} onRetry={() => void query.refetch()} /></>;
  const job = query.data;
  const match = job.match;
  return (
    <article>
      {back}
      <header className="mb-6">
        <div className="flex items-start gap-4"><CompanyLogo job={job} size="size-12" />
          <div className="min-w-0"><h1 className="text-xl font-semibold tracking-tight break-words">{job.title}</h1>
            <p className="text-ink-2">{safeUrl(job.company_url) ? <a href={safeUrl(job.company_url)} target="_blank" rel="noopener" className="underline hover:text-ink">{job.company}</a> : job.company}{job.category && ` · ${job.category}`}</p></div></div>
        {job.status === "expired" && <p className="mt-4 rounded-lg bg-bad-soft px-3 py-2 text-sm text-bad">This listing is closed. {job.expired_reason}.</p>}
        <div className="mt-4"><JobFacts job={job} /></div>
        <div className="mt-5"><Track job={job} /></div>
      </header>
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        {match && (
          <section aria-labelledby="analysis" className="panel p-5 lg:order-2">
            <h2 id="analysis" className="font-semibold">How it fits you</h2>
            <p className="mt-0.5 mb-4 text-[0.8125rem] text-ink-3">{methodText(match)}. Not part of the original posting.</p>
            <Score match={match} large />
            <p className="mt-3 text-sm">{match.explanation}</p>
            <p className="mt-3 text-sm"><span className="font-medium">Suggested next step: </span>{match.recommended_action}.</p>
            <div className="mt-4"><SkillList matched={match.matched_skills} missing={match.missing_skills} limit={20} /></div>
            {match.concerns.length > 0 && <div className="mt-4"><h3 className="text-sm font-medium">Things to check</h3><ul className="mt-1 list-disc space-y-1 pl-4 text-[0.8125rem] text-ink-2">{match.concerns.map((c) => <li key={c}>{c}</li>)}</ul></div>}
            <h3 className="mt-5 mb-3 border-t pt-4 text-sm font-medium">Score breakdown</h3>
            <Breakdown match={match} />
          </section>
        )}
        <div className="space-y-6">
          <ContactPanel job={job} />
          <section aria-labelledby="posting" className="panel p-5 sm:p-6">
            <h2 id="posting" className="font-semibold">From the original posting</h2>
            <p className="mt-0.5 mb-5 text-[0.8125rem] text-ink-3">
              {job.posted_at ? `Posted ${date(job.posted_at)}` : "Posting date not stated"}{job.expires_at && `, closes ${date(job.expires_at)}`}. Last seen {ago(job.last_seen_at)}.</p>
            <div className="mb-5 space-y-3 empty:hidden"><Skills label="Required skills" items={job.required_skills} /><Skills label="Preferred skills" items={job.preferred_skills} /><Skills label="Other skills mentioned" items={job.mentioned_skills} />
              {job.education && <p className="text-sm"><span className="font-medium">Education mentioned: </span>{job.education}</p>}</div>
            <Description text={job.description} />
          </section>
          <section aria-labelledby="found" className="panel p-5 sm:p-6">
            <h2 id="found" className="font-semibold">Where we found it</h2>
            <ul className="mt-3 space-y-2">{job.sources.map((s) => (
              <li key={s.url} className="flex flex-wrap items-baseline justify-between gap-x-4 text-sm"><a href={safeUrl(s.url)} target="_blank" rel="noopener" className="font-medium text-accent underline">{s.source_name}</a>
                <span className="text-ink-3">{s.is_open ? "Seen" : "Closed, last seen"} {dateTime(s.last_seen_at)}</span></li>))}</ul>
          </section>
        </div>
      </div>
    </article>
  );
}
