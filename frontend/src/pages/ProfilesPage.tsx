import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { SearchForm, pickCriteria } from "../components/SearchForm";
import { Button, Dialog, EmptyState, ErrorState, Field, PageHeader, Skeleton } from "../components/ui";
import { useToast } from "../contexts/ToastContext";
import { api } from "../services/api";
import type { Criteria, Profile } from "../types/api";
import { EXPERIENCE, dateTime } from "../utils/format";
import { INTERVALS } from "../utils/schedule";

function Editor({ profile, onClose }: { profile?: Profile; onClose: () => void }) {
  const client = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState(profile?.name ?? "");
  const [touched, setTouched] = useState(false);
  const save = useMutation({
    mutationFn: (criteria: Criteria) => (profile ? api.updateProfile(profile.id, { ...criteria, name: name.trim() }) : api.createProfile({ ...criteria, name: name.trim() })),
    onSuccess: async () => { await Promise.all([client.invalidateQueries({ queryKey: ["profiles"] }), client.invalidateQueries({ queryKey: ["jobs"] })]); toast("Search saved"); onClose(); },
  });
  return (
    <Dialog title={profile ? "Edit saved search" : "New saved search"} onClose={onClose}>
      <div className="mb-5"><Field label="Name" error={touched && !name.trim() ? "Enter a name." : undefined}>{(p) => <input {...p} className="field" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}</Field></div>
      <SearchForm initial={profile && pickCriteria(profile.criteria)} submitLabel="Save" busy={save.isPending} error={save.error} onSubmit={(c) => { setTouched(true); if (name.trim()) save.mutate(c); }} extra={<Button variant="ghost" onClick={onClose}>Cancel</Button>} />
    </Dialog>
  );
}

function ProfileCard({ profile, onEdit }: { profile: Profile; onEdit: () => void }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);
  const refresh = () => client.invalidateQueries({ queryKey: ["profiles"] });
  const onError = (e: Error) => toast(e.message, "error");
  const run = useMutation({ mutationFn: () => api.startSearch({ profile_id: profile.id }), onError, onSuccess: (s) => { client.setQueryData(["search", s.id], s); void client.invalidateQueries({ queryKey: ["searches"] }); void navigate(`/searches/${s.id}`); } });
  const schedule = useMutation({ mutationFn: async (hours: number): Promise<unknown> => (hours ? api.enableMonitoring(profile.id, hours) : api.disableMonitoring(profile.id)), onError, onSuccess: async (_, hours) => { await refresh(); toast(hours ? "Automatic searches are on. The first one starts within a minute." : "Automatic searches are off"); } });
  const remove = useMutation({ mutationFn: () => api.deleteProfile(profile.id), onError, onSuccess: async () => { toast("Saved search deleted"); await client.invalidateQueries(); } });
  const c = profile.criteria;
  return (
    <li className="panel p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0"><h2 className="font-semibold">{profile.name}</h2>
          <p className="text-sm text-ink-2">{c.role} · {EXPERIENCE[c.experience]} · {c.locations.join(" or ") || "Any location"}</p>
          {c.skills.length > 0 && <p className="text-sm text-ink-3">{c.skills.join(", ")}</p>}</div>
        <Button variant="primary" icon={Play} loading={run.isPending} onClick={() => run.mutate()}>Search now</Button>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 border-t pt-4 text-sm">
        <label className="flex items-center gap-2">Runs <select className="field w-auto" disabled={schedule.isPending} value={profile.schedule?.enabled ? profile.schedule.interval_hours : 0} onChange={(e) => schedule.mutate(Number(e.target.value))}>{INTERVALS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label>
        {profile.schedule?.enabled && <span className="text-ink-3">Next: {dateTime(profile.schedule.next_run_at)}</span>}
        <div className="ml-auto flex gap-1">
          {profile.last_search_id && <Link to={`/searches/${profile.last_search_id}`} className="inline-flex min-h-8 items-center px-2 text-[0.8125rem] font-medium text-accent hover:underline">Latest results</Link>}
          <Button size="sm" variant="ghost" icon={Pencil} onClick={onEdit}>Edit</Button><Button size="sm" variant="ghost" icon={Trash2} onClick={() => setConfirming(true)}>Delete</Button></div>
      </div>
      {confirming && <Dialog title={`Delete “${profile.name}”?`} onClose={() => setConfirming(false)}><p className="text-ink-2">Its schedule, search history and match scores will be deleted. Saved jobs and applications are kept.</p><div className="mt-5 flex justify-end gap-2"><Button onClick={() => setConfirming(false)}>Keep</Button><Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>Delete</Button></div></Dialog>}
    </li>
  );
}

export function ProfilesPage() {
  const query = useQuery({ queryKey: ["profiles"], queryFn: api.profiles });
  const [editing, setEditing] = useState<Profile | "new" | null>(null);
  return (
    <>
      <PageHeader title="Saved searches" description="Run a search again with one click, or let it run on a schedule." actions={<Button variant="primary" icon={Plus} onClick={() => setEditing("new")}>New saved search</Button>} />
      {query.isPending ? <div role="status" aria-label="Loading saved searches"><Skeleton className="h-36" /></div> : query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : query.data.length === 0
        ? <EmptyState icon={Bookmark} title="No saved searches yet">Save one here, or use “Save search” above any search results.</EmptyState>
        : <ul className="space-y-3">{query.data.map((p) => <ProfileCard key={p.id} profile={p} onEdit={() => setEditing(p)} />)}</ul>}
      {editing && <Editor profile={editing === "new" ? undefined : editing} onClose={() => setEditing(null)} />}
    </>
  );
}
