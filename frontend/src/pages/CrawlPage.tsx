import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CircleX, Link2, LoaderCircle, Search as SearchIcon } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { JobResults } from "../components/JobResults";
import { Button, EmptyState, ErrorState, Field, PageHeader, Skeleton, buttonClass } from "../components/ui";
import { isRunning, useSearchProgress } from "../hooks/useSearchProgress";
import { ApiError, api } from "../services/api";
import type { Search } from "../types/api";
import { ago, plural, safeUrl } from "../utils/format";

const shortUrl = (url = "") => url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");

/** Paste the link of one careers page and get the jobs on it. "/crawl" shows the latest page. */
export function CrawlPage() {
  const params = useParams();
  const navigate = useNavigate();
  const client = useQueryClient();
  const history = useQuery({ queryKey: ["searches", "page"], queryFn: () => api.pageCrawls(10) });
  const searches = useQuery({ queryKey: ["searches", 1], queryFn: () => api.searches(1) });
  const id = params.id ? Number(params.id) : history.data?.[0]?.id;
  const crawl = useSearchProgress(id);
  const start = useMutation({
    mutationFn: api.crawlPage,
    onSuccess: (started) => {
      client.setQueryData(["search", started.id], started);
      void client.invalidateQueries({ queryKey: ["searches"] });
      void navigate(`/crawl/${started.id}`);
    },
  });

  const header = <PageHeader title="Crawl a careers page" description="Paste the link of a company’s careers page. We open it, follow the job links on it and list every job we find." />;
  if (history.isPending || searches.isPending) return <>{header}<div role="status" aria-label="Loading"><Skeleton className="h-32" /></div></>;
  const failed = history.error ?? searches.error;
  if (failed) return <>{header}<ErrorState error={failed} onRetry={() => { void history.refetch(); void searches.refetch(); }} /></>;
  const role = searches.data?.[0]?.criteria.role;
  if (!role && !history.data?.length) return (
    <>{header}<EmptyState icon={SearchIcon} title="Search for a job role first" action={<Link to="/" className={buttonClass("primary")}>Go to Search</Link>}>
      The jobs on a careers page are scored against your latest search, so we need to know what you are looking for.</EmptyState></>
  );

  const others = (history.data ?? []).filter((c) => c.id !== id);
  return (
    <>
      {header}
      <div className="panel mb-6 p-4 sm:p-6">
        <UrlForm busy={start.isPending} error={start.error} hint={role && `Jobs are scored against your latest search, “${role}”.`} onSubmit={(url) => start.mutate(url)} />
      </div>
      {id !== undefined && (crawl.isError ? <ErrorState error={crawl.error} onRetry={() => void crawl.refetch()} /> : !crawl.data ? <Skeleton className="h-20" /> : (
        <>
          <CrawlStatus crawl={crawl.data} />
          {(isRunning(crawl.data) || crawl.data.jobs_found > 0) && <JobResults key={crawl.data.id} searchId={crawl.data.id} running={isRunning(crawl.data)} defaultScore="0" />}
        </>
      ))}
      {others.length > 0 && (
        <section aria-labelledby="earlier" className="mt-8">
          <h2 id="earlier" className="mb-3 font-semibold">Earlier pages</h2>
          <ul className="panel">
            {others.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-x-4 px-4 py-2 text-sm not-first:border-t">
                <Link to={`/crawl/${c.id}`} className="min-w-0 flex-1 truncate py-1 font-medium hover:text-accent hover:underline">{shortUrl(c.criteria.page_url)}</Link>
                <span className="text-[0.8125rem] text-ink-2">{isRunning(c) ? "Running" : plural(c.jobs_found, "job")}, {ago(c.created_at)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function UrlForm({ busy, error, hint, onSubmit }: { busy: boolean; error: Error | null; hint?: string; onSubmit: (url: string) => void }) {
  const [url, setUrl] = useState("");
  const [missing, setMissing] = useState(false);
  const problem = missing ? "Paste the link of a careers page." : error instanceof ApiError ? error.fields.url ?? error.message : error?.message;
  function submit(event: FormEvent) {
    event.preventDefault();
    setMissing(!url.trim());
    if (url.trim()) onSubmit(url.trim());
  }
  return (
    <form onSubmit={submit} noValidate>
      <Field label="Careers page link" hint={hint} error={problem}>
        {(p) => (
          <div className="flex flex-col gap-2 sm:flex-row">
            <input {...p} type="url" inputMode="url" autoComplete="url" className="field sm:flex-1" value={url} maxLength={2000} onChange={(e) => { setUrl(e.target.value); setMissing(false); }} placeholder="https://company.com/careers" />
            <Button type="submit" variant="primary" icon={Link2} loading={busy}>Find jobs</Button>
          </div>
        )}
      </Field>
    </form>
  );
}

function CrawlStatus({ crawl }: { crawl: Search }) {
  const running = isRunning(crawl);
  const run = crawl.sources[0];
  const url = crawl.criteria.page_url;
  const empty = !running && crawl.jobs_found === 0;
  const [Icon, tone] = running ? [LoaderCircle, "animate-spin text-accent"] : crawl.status === "failed" ? [CircleX, "text-bad"] : empty || crawl.status === "partial" ? [CircleAlert, "text-warn"] : [CircleCheck, "text-good"];
  const text = crawl.status === "queued" ? "Waiting to start" : crawl.status === "matching" ? "Ranking the jobs" : running ? `Reading the page and its job links: ${plural(crawl.jobs_found, "job")} so far`
    : crawl.status === "failed" ? crawl.jobs_found ? `Stopped early, with ${plural(crawl.jobs_found, "job")} found` : "This page could not be read" : empty ? "No jobs found on this page" : `${plural(crawl.jobs_found, "job")} found, ${crawl.jobs_relevant} relevant to you`;
  return (
    <section className="panel mb-6 flex items-start gap-3 px-4 py-3" aria-label="Crawl progress">
      <Icon className={`mt-0.5 size-4 shrink-0 ${tone}`} aria-hidden />
      <div className="min-w-0">
        <p className="font-medium" role="status">{text}</p>
        <p className="mt-0.5 text-[0.8125rem] break-words text-ink-2"><a href={safeUrl(url)} target="_blank" rel="noopener" className="underline hover:text-ink">{shortUrl(url)}</a>{crawl.finished_at && `, finished ${ago(crawl.finished_at)}`}</p>
        {running ? <p className="mt-0.5 text-[0.8125rem] text-ink-2">This can take a few minutes, because pages are opened slowly to go easy on the site.</p>
          : (run?.message ?? crawl.error) && <p className="mt-1 text-sm break-words text-ink-2">{run?.message ?? crawl.error}</p>}
      </div>
    </section>
  );
}
