import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ClipboardList, ExternalLink, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { ShowMore } from "../components/ShowMore";
import { Badge, Button, Dialog, EmptyState, ErrorState, Field, PageHeader, Skeleton } from "../components/ui";
import { useToast } from "../contexts/ToastContext";
import { useList } from "../hooks/useList";
import { api } from "../services/api";
import type { Application, ApplicationStatus } from "../types/api";
import { APPLICATION, safeUrl, toLocalInput } from "../utils/format";

function Row({ item }: { item: Application }) {
  const client = useQueryClient();
  const toast = useToast();
  const [notes, setNotes] = useState(item.notes);
  const [confirming, setConfirming] = useState(false);
  const refresh = () => Promise.all([client.invalidateQueries({ queryKey: ["applications"] }), client.invalidateQueries({ queryKey: ["jobs"] }), client.invalidateQueries({ queryKey: ["job", item.job.id] })]);
  const update = useMutation({
    mutationFn: (body: Parameters<typeof api.updateApplication>[1]) => api.updateApplication(item.id, body),
    onSuccess: async () => { toast("Application updated"); await refresh(); }, onError: (e) => toast(e.message, "error"),
  });
  const remove = useMutation({ mutationFn: () => api.deleteApplication(item.id), onSuccess: async () => { toast("Application removed"); await refresh(); }, onError: (e) => toast(e.message, "error") });
  return (
    <li className="panel p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0"><h2 className="font-semibold"><Link to={`/jobs/${item.job.id}`} className="hover:text-accent hover:underline">{item.job.title}</Link> {item.job.status === "expired" && <Badge tone="bad">Closed</Badge>}</h2><p className="text-sm text-ink-2">{item.job.company}{item.job.location && ` · ${item.job.location}`}</p></div>
        <select aria-label={`Status of ${item.job.title}`} className="field w-auto" value={item.status} disabled={update.isPending} onChange={(e) => update.mutate({ status: e.target.value as ApplicationStatus })}>{Object.entries(APPLICATION).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      </div>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <Field label="Applied on">{(p) => <input {...p} type="date" className="field" value={item.applied_on ?? ""} onChange={(e) => update.mutate({ applied_on: e.target.value || null })} />}</Field>
        <Field label="Interview">{(p) => <input {...p} type="datetime-local" className="field" key={item.interview_at} defaultValue={toLocalInput(item.interview_at)} onBlur={(e) => { if (e.target.value !== toLocalInput(item.interview_at)) update.mutate({ interview_at: e.target.value ? new Date(e.target.value).toISOString() : null }); }} />}</Field>
        <div className="sm:col-span-2"><Field label="Notes">{(p) => <textarea {...p} rows={2} maxLength={10000} className="field resize-y" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Contacts, questions, next steps" />}</Field></div>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {notes !== item.notes && <Button size="sm" variant="primary" loading={update.isPending} onClick={() => update.mutate({ notes })}>Save notes</Button>}
        <a href={safeUrl(item.job.apply_url)} target="_blank" rel="noopener" className="inline-flex min-h-8 items-center gap-1 text-[0.8125rem] font-medium text-accent hover:underline">Open posting<ExternalLink className="size-3.5" aria-hidden /></a>
        <Button size="sm" variant="ghost" icon={Trash2} className="ml-auto" onClick={() => setConfirming(true)}>Remove</Button>
      </div>
      {confirming && <Dialog title="Stop tracking this job?" onClose={() => setConfirming(false)}><p className="text-ink-2">Your notes and dates for {item.job.title} at {item.job.company} will be deleted.</p><div className="mt-5 flex justify-end gap-2"><Button onClick={() => setConfirming(false)}>Keep</Button><Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>Delete</Button></div></Dialog>}
    </li>
  );
}

export function ApplicationsPage() {
  const [params, setParams] = useSearchParams();
  const status = (params.get("status") ?? "") as ApplicationStatus | "";
  const list = useList({ queryKey: ["applications", status], load: (cursor) => api.applications({ status: status || undefined, cursor }) });
  return (
    <>
      <PageHeader title="Applications" description="Keep track of jobs you’re pursuing. You always apply yourself, on the employer’s site."
        actions={<select aria-label="Filter by status" className="field w-auto" value={status} onChange={(e) => setParams(e.target.value ? { status: e.target.value } : {})}><option value="">All statuses</option>{Object.entries(APPLICATION).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>} />
      {list.isPending ? <div role="status" aria-label="Loading applications" className="space-y-3"><Skeleton className="h-48" /><Skeleton className="h-48" /></div> : list.failed ? <ErrorState error={list.error!} onRetry={() => void list.refetch()} /> : list.items.length === 0 ? (
        <EmptyState icon={ClipboardList} title={status ? `Nothing marked as ${APPLICATION[status].toLowerCase()}` : "You’re not tracking any jobs yet"}>{!status && "Open a job and choose a status under “Track this job”."}</EmptyState>
      ) : <><ul className="space-y-3">{list.items.map((a) => <Row key={a.id} item={a} />)}</ul><ShowMore list={list} /></>}
    </>
  );
}
