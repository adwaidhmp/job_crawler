import { useQuery } from "@tanstack/react-query";
import { Badge, ErrorState, PageHeader, Skeleton } from "../components/ui";
import { api } from "../services/api";
import type { Source } from "../types/api";
import { ago } from "../utils/format";

function state(source: Source): { tone: "good" | "warn" | "bad" | "neutral"; text: string } {
  if (!source.available) return { tone: "neutral", text: "Not set up" };
  if (source.consecutive_failures > 0) return { tone: "bad", text: "Failing" };
  if (source.last_error) return { tone: "warn", text: "Partly working" };
  return source.last_success_at ? { tone: "good", text: "Working" } : { tone: "neutral", text: "Not used yet" };
}

export function SourcesPage() {
  const query = useQuery({ queryKey: ["sources"], queryFn: api.sources });
  return (
    <>
      <PageHeader title="Sources" description="Where jobs come from, and how each source did in the last search. Sites that forbid automated access, such as LinkedIn, Indeed and Naukri, are not used." />
      {query.isPending ? <div role="status" aria-label="Loading sources"><Skeleton className="h-96" /></div> : query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : (
        <ul className="panel">
          {[...query.data].sort((a, b) => Number(b.available) - Number(a.available)).map((s) => {
            const { tone, text } = state(s);
            return (
              <li key={s.key} className="px-4 py-4 not-first:border-t sm:px-5">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1"><h2 className="font-medium"><a href={s.homepage} target="_blank" rel="noopener" className="hover:underline">{s.name}</a></h2><Badge tone={tone}>{text}</Badge>
                  <span className="ml-auto text-[0.8125rem] text-ink-3">{s.last_success_at ? `Last answered ${ago(s.last_success_at)}` : s.available ? "Never searched" : ""}</span></div>
                <p className="mt-1 max-w-[80ch] text-sm text-ink-2">{s.access_notes}</p>
                {(s.reason ?? s.last_error) && <p className="mt-1 text-sm break-words text-ink-2"><span className="font-medium text-ink">{s.reason ? "To use it: " : "Last problem: "}</span>{s.reason ?? s.last_error}</p>}
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
