import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookmarkPlus, Pencil, RefreshCw } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { JobResults } from "../components/JobResults";
import { SaveSearchDialog } from "../components/SaveSearchDialog";
import { SearchForm, pickCriteria, withProfileSkills } from "../components/SearchForm";
import { SearchProgress, SummaryStrip } from "../components/SearchProgress";
import { Button, ErrorState, PageHeader, Skeleton } from "../components/ui";
import { isRunning, useSearchProgress } from "../hooks/useSearchProgress";
import { api } from "../services/api";
import type { Criteria } from "../types/api";
import { EXPERIENCE } from "../utils/format";

const describe = (c: Criteria) => [EXPERIENCE[c.experience], c.locations.join(" or ") || "any location", c.skills.length ? c.skills.join(", ") : null].filter(Boolean).join(" · ");

/** The dashboard: the search form, and below it the live or finished search. "/" shows the latest search. */
export function SearchPage() {
  const params = useParams();
  const navigate = useNavigate();
  const client = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const latest = useQuery({ queryKey: ["searches", 1], queryFn: () => api.searches(1), enabled: !params.id });
  const id = params.id ? Number(params.id) : latest.data?.[0]?.id;
  const search = useSearchProgress(id);
  const profile = useQuery({ queryKey: ["account-profile"], queryFn: api.accountProfile, staleTime: 60_000 });
  const start = useMutation({
    mutationFn: (criteria: Criteria) => api.startSearch({ criteria }),
    onSuccess: (started) => {
      client.setQueryData(["search", started.id], started);
      void client.invalidateQueries({ queryKey: ["searches"] });
      setEditing(false);
      void navigate(`/searches/${started.id}`);
    },
  });

  if (!params.id && latest.isPending) return <div role="status" aria-label="Loading"><Skeleton className="mb-6 h-7 w-56" /><Skeleton className="h-64" /></div>;
  if (latest.isError) return <ErrorState error={latest.error} onRetry={() => void latest.refetch()} />;
  if (id === undefined) return (
    <>
      <PageHeader title="Find jobs that fit you" description="Tell us what you’re looking for. We search every available source at once, remove duplicates and rank what we find." />
      <div className="panel p-4 sm:p-6"><SearchForm busy={start.isPending} error={start.error} onSubmit={(c) => start.mutate(c)} /></div>
    </>
  );
  if (search.isError) return <ErrorState error={search.error} onRetry={() => void search.refetch()} />;
  if (!search.data) return <div role="status" aria-label="Loading search"><Skeleton className="mb-6 h-7 w-56" /><Skeleton className="h-20" /></div>;

  const data = search.data;
  const running = isRunning(data);
  return (
    <>
      <PageHeader title={data.criteria.role} description={describe(data.criteria)} actions={!editing && (
        <div className="flex flex-wrap gap-2">
          {!data.profile_saved && <Button icon={BookmarkPlus} onClick={() => setSaving(true)}>Save search</Button>}
          <Button icon={RefreshCw} disabled={running || profile.isPending} loading={start.isPending} onClick={() => start.mutate(withProfileSkills(pickCriteria(data.criteria), profile.data))}>Search again</Button>
          <Button variant="primary" icon={Pencil} onClick={() => setEditing(true)}>Edit search</Button>
        </div>)} />
      {start.error && !editing && <p role="alert" className="mb-4 rounded-lg bg-bad-soft px-3 py-2 text-sm text-bad">{start.error.message}</p>}
      {editing && <div className="panel mb-6 p-4 sm:p-6"><SearchForm key={data.id} initial={data.criteria} busy={start.isPending} error={start.error} onSubmit={(c) => start.mutate(c)} extra={<Button variant="ghost" onClick={() => { setEditing(false); start.reset(); }}>Cancel</Button>} /></div>}
      <div className="mb-8 space-y-3"><SummaryStrip search={data} /><SearchProgress key={data.id} search={data} /></div>
      <JobResults searchId={data.id} running={running} />
      {saving && <SaveSearchDialog criteria={data.criteria} onClose={() => setSaving(false)} />}
    </>
  );
}
