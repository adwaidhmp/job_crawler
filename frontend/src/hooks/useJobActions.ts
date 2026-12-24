import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useToast } from "../contexts/ToastContext";
import { api } from "../services/api";
import type { ApplicationStatus, Job } from "../types/api";
import { APPLICATION, today } from "../utils/format";

/** Save, unsave and track a job. Tracking only records what the user did; nothing is ever submitted. */
export function useJobActions(job: Pick<Job, "id" | "is_saved" | "application_status">) {
  const client = useQueryClient();
  const toast = useToast();
  const refresh = () => Promise.all([
    client.invalidateQueries({ queryKey: ["jobs"] }), client.invalidateQueries({ queryKey: ["job", job.id] }), client.invalidateQueries({ queryKey: ["applications"] })]);
  const onError = (error: Error) => toast(error.message, "error");

  const toggleSave = useMutation({
    mutationFn: () => (job.is_saved ? api.unsaveJob(job.id) : api.saveJob(job.id)),
    onSuccess: async () => { toast(job.is_saved ? "Removed from saved jobs" : "Job saved"); await refresh(); }, onError,
  });
  const track = useMutation({
    mutationFn: async (status: ApplicationStatus) => {
      const applied = status === "applied" ? { applied_on: today() } : {};
      if (!job.application_status) return api.createApplication({ job_id: job.id, status, ...applied });
      const existing = (await api.applications({ job_id: job.id })).items[0];
      if (!existing) return api.createApplication({ job_id: job.id, status, ...applied });
      return api.updateApplication(existing.id, { status, ...(existing.applied_on ? {} : applied) });
    },
    onSuccess: async (_, status) => { toast(status === "not_interested" ? "Hidden from your results" : `Marked as ${APPLICATION[status].toLowerCase()}`); await refresh(); }, onError,
  });
  /** Undoes “applied”. The entry is only deleted when it holds nothing the user wrote. */
  const undoApplied = useMutation({
    mutationFn: async () => {
      const existing = (await api.applications({ job_id: job.id })).items[0];
      if (!existing) return;
      if (existing.notes || existing.interview_at) await api.updateApplication(existing.id, { status: "interested", applied_on: null });
      else await api.deleteApplication(existing.id);
    },
    onSuccess: async () => { toast("No longer marked as applied"); await refresh(); }, onError,
  });
  return { toggleSave, track, undoApplied };
}
