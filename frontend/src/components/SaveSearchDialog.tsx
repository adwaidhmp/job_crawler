import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useToast } from "../contexts/ToastContext";
import { api } from "../services/api";
import type { Criteria } from "../types/api";
import { INTERVALS } from "../utils/schedule";
import { pickCriteria } from "./SearchForm";
import { Button, Dialog, Field } from "./ui";

/** Saves a search under a name, and can turn on automatic searches in the same step. */
export function SaveSearchDialog({ criteria, onClose }: { criteria: Criteria; onClose: () => void }) {
  const client = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState(criteria.role);
  const [interval, setInterval] = useState(0);
  const save = useMutation({
    mutationFn: async () => {
      const profile = await api.createProfile({ ...pickCriteria(criteria), name: name.trim() });
      if (interval) await api.enableMonitoring(profile.id, interval);
    },
    onSuccess: async () => {
      await Promise.all([client.invalidateQueries({ queryKey: ["profiles"] }), client.invalidateQueries({ queryKey: ["search"] }), client.invalidateQueries({ queryKey: ["searches"] })]);
      toast(interval ? "Search saved. It will run automatically." : "Search saved");
      onClose();
    },
  });
  const submit = (event: FormEvent) => { event.preventDefault(); if (name.trim()) save.mutate(); };
  return (
    <Dialog title="Save this search" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <Field label="Name" error={name.trim() ? undefined : "Enter a name."}>{(p) => <input {...p} className="field" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Search automatically" hint="You’ll be notified about new matching jobs.">{(p) => <select {...p} className="field" value={interval} onChange={(e) => setInterval(Number(e.target.value))}>{INTERVALS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>}</Field>
        {save.error && <p role="alert" className="text-sm text-bad">{save.error.message}</p>}
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" loading={save.isPending}>Save search</Button></div>
      </form>
    </Dialog>
  );
}
