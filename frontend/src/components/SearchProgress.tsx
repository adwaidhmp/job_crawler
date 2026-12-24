import { CircleAlert, CircleCheck, CircleDashed, CircleMinus, CircleX, LoaderCircle, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { isRunning } from "../hooks/useSearchProgress";
import type { RunStatus, Search } from "../types/api";
import { ago, dateTime, plural } from "../utils/format";
import { Button } from "./ui";

const STATUS: Record<RunStatus, { icon: LucideIcon; text: string; className: string }> = {
  pending: { icon: CircleDashed, text: "Waiting", className: "text-ink-3" }, running: { icon: LoaderCircle, text: "Searching", className: "text-accent animate-spin" },
  succeeded: { icon: CircleCheck, text: "Searched", className: "text-good" }, partial: { icon: CircleAlert, text: "Partly searched", className: "text-warn" },
  failed: { icon: CircleX, text: "Failed", className: "text-bad" }, skipped: { icon: CircleMinus, text: "Not used", className: "text-ink-3" },
};

export function SummaryStrip({ search }: { search: Search }) {
  const running = isRunning(search);
  const searched = search.sources_succeeded + search.sources_partial;
  const items: [string, number, string?][] = [
    ["Jobs discovered", search.jobs_found], ["Relevant jobs", search.jobs_relevant], ["High-match jobs", search.jobs_high_match], ["New jobs", search.jobs_new],
    ["Sources searched", searched, `of ${search.sources.length - search.sources_skipped}`], ["Sources failed", search.sources_failed],
  ];
  return (
    <dl className="panel grid grid-cols-2 overflow-hidden sm:grid-cols-3 xl:grid-cols-6" aria-label={running ? "Results so far" : "Results"}>
      {items.map(([label, value, of]) => (
        <div key={label} className="-mt-px -ml-px flex flex-col border-t border-l px-4 py-3">
          <dt className="text-[0.8125rem] text-ink-2">{label}</dt>
          <dd className={`mt-0.5 text-xl font-semibold tabular-nums ${label === "Sources failed" && value > 0 ? "text-bad" : ""}`}>{value.toLocaleString()}{of && <span className="ml-1 text-sm font-normal text-ink-3">{of}</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

function headline(search: Search): string {
  const total = search.sources.length - search.sources_skipped;
  const finished = search.sources_succeeded + search.sources_partial + search.sources_failed;
  switch (search.status) {
    case "queued": return "Waiting for a worker to start this search";
    case "crawling": return total ? `Searching sources: ${finished} of ${total} finished` : "Preparing the search";
    case "matching": return search.jobs_ai_analyzed ? `Analysing jobs with AI: ${search.jobs_ai_analyzed} done` : "Ranking the jobs";
    case "completed": return `All ${total} available sources were searched`;
    case "partial": return `Search finished, but ${plural(search.sources_failed + search.sources_partial, "source")} did not answer completely`;
    case "failed": return "The search did not finish";
  }
}

const AI_NOTE: Partial<Record<Search["ai_status"], string>> = {
  disabled: "Ranked with rules. Add an OpenAI API key on the server for AI analysis.", unavailable: "The AI service was not available, so jobs were ranked with rules.",
  partial: "AI analysed some of the jobs. The rest were ranked with rules.",
};

export function SearchProgress({ search }: { search: Search }) {
  const running = isRunning(search);
  const [open, setOpen] = useState<boolean | null>(null);
  const expanded = open ?? running;
  const note = !running && (search.ai_status === "used" ? `AI analysed the ${plural(search.jobs_ai_analyzed, "best match", "best matches")}.` : AI_NOTE[search.ai_status]);
  return (
    <section className="panel" aria-label="Search progress">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <div className="min-w-0 flex-1 basis-72">
          <p className="flex items-center gap-2 font-medium" role="status">{running && <LoaderCircle className="size-4 shrink-0 animate-spin text-accent" aria-hidden />}{headline(search)}</p>
          <p className="mt-0.5 text-[0.8125rem] text-ink-2">
            {plural(search.listings_scanned, "listing")} read.{" "}
            {search.finished_at ? <time dateTime={search.finished_at} title={dateTime(search.finished_at)}>Finished {ago(search.finished_at)}.</time> : search.started_at && `Started ${ago(search.started_at)}.`} {search.error} {note}
          </p>
        </div>
        <Button size="sm" aria-expanded={expanded} aria-controls="source-runs" onClick={() => setOpen(!expanded)}>{expanded ? "Hide sources" : "Show sources"}</Button>
      </div>
      <ul id="source-runs" hidden={!expanded} className="border-t">
        {search.sources.map((run) => {
          const { icon: Icon, text, className } = STATUS[run.status];
          return (
            <li key={run.source_key} className="grid grid-cols-[1rem_minmax(0,1fr)_auto] items-start gap-x-3 px-4 py-2 text-sm not-first:border-t">
              <Icon className={`mt-0.5 size-4 ${className}`} aria-hidden />
              <div className="min-w-0"><span className="font-medium">{run.name}</span> <span className="text-ink-3">{text}</span>{run.message && <p className="text-[0.8125rem] break-words text-ink-2">{run.message}</p>}</div>
              {run.status !== "skipped" && run.status !== "pending" && <span className="text-right text-[0.8125rem] text-ink-2 tabular-nums">{run.jobs_kept.toLocaleString()} of {run.listings_scanned.toLocaleString()} kept</span>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
