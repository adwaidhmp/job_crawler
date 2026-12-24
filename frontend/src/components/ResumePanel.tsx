import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileText, Trash2, Upload } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { useToast } from "../contexts/ToastContext";
import { api } from "../services/api";
import { ago } from "../utils/format";
import { Button, buttonClass, Dialog, Skeleton } from "./ui";

const MAX_MB = 5;
const size = (bytes: number) => (bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`);

function check(file: File) {
  if (!/\.(pdf|docx?)$/i.test(file.name)) throw new Error("Please choose a PDF or Word file (.pdf, .doc or .docx).");
  if (file.size > MAX_MB * 1024 * 1024) throw new Error(`This file is larger than ${MAX_MB} MB. Please choose a smaller one.`);
}

/** Uploads at once, apart from the profile form and its Save button. */
export function ResumePanel() {
  const toast = useToast();
  const client = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const resume = useQuery({ queryKey: ["resume"], queryFn: api.resume });
  const upload = useMutation({
    mutationFn: async (file: File) => { check(file); return api.uploadResume(file); },
    onSuccess: (saved) => { client.setQueryData(["resume"], saved); toast("Resume uploaded."); },
  });
  const remove = useMutation({
    mutationFn: api.deleteResume,
    onSuccess: () => { client.setQueryData(["resume"], null); toast("Resume deleted."); },
    onSettled: () => setConfirming(false),
  });
  const saved = resume.data;
  const problem = upload.error ?? remove.error ?? resume.error;
  function send(file: File | null | undefined) {
    if (!file || upload.isPending) return;
    remove.reset();
    upload.mutate(file);
  }
  const drop = {
    onDragOver: (e: DragEvent) => { e.preventDefault(); setDragging(true); },
    onDragLeave: () => setDragging(false),
    onDrop: (e: DragEvent) => { e.preventDefault(); setDragging(false); send(e.dataTransfer.files[0]); },
  };

  return (
    <section className="panel p-5" aria-labelledby="resume-heading">
      <h2 id="resume-heading" className="font-semibold">Resume</h2>
      <p className="mt-0.5 text-sm text-ink-2">Keep your resume here to have it ready when you apply. PDF or Word, up to {MAX_MB} MB. Only you can see it.</p>
      <input ref={input} type="file" accept=".pdf,.doc,.docx" hidden aria-label="Resume file" onChange={(e) => { send(e.target.files?.[0]); e.target.value = ""; }} />
      {resume.isPending ? <div role="status" aria-label="Loading resume"><Skeleton className="mt-4 h-20" /></div> : !resume.isError && (
        <div {...drop} className={`mt-4 rounded-lg border p-4 ${saved ? "" : "border-dashed border-line-strong/60"} ${dragging ? "border-accent bg-accent-soft" : ""}`}>
          {saved ? (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
              <FileText className="size-6 shrink-0 text-accent" aria-hidden />
              <div className="min-w-0 flex-1 basis-48"><p className="truncate font-medium" title={saved.filename}>{saved.filename}</p><p className="text-sm text-ink-3">{size(saved.size)}, uploaded {ago(saved.uploaded_at)}</p></div>
              <div className="flex flex-wrap gap-2">
                <a href="/api/auth/me/resume/file" download={saved.filename} className={buttonClass("secondary", "sm")}><Download className="size-4" aria-hidden />Download</a>
                <Button size="sm" icon={Upload} loading={upload.isPending} onClick={() => input.current?.click()}>Replace</Button>
                <Button size="sm" variant="ghost" icon={Trash2} disabled={upload.isPending} onClick={() => setConfirming(true)}>Delete</Button>
              </div>
            </div>
          ) : (
            <div className="flex flex-col items-center gap-2 py-4 text-center">
              <Button icon={Upload} loading={upload.isPending} onClick={() => input.current?.click()}>Upload resume</Button>
              <p className="text-sm text-ink-3">or drag the file here</p>
            </div>
          )}
        </div>
      )}
      {problem && <p role="alert" className="mt-4 rounded-lg bg-bad-soft px-3 py-2 text-sm text-bad">{problem.message}</p>}
      {confirming && <Dialog title="Delete your resume?" onClose={() => setConfirming(false)}><p className="text-ink-2">{saved?.filename} will be removed from this app.</p><div className="mt-5 flex justify-end gap-2"><Button onClick={() => setConfirming(false)}>Cancel</Button><Button variant="danger" loading={remove.isPending} onClick={() => { upload.reset(); remove.mutate(); }}>Delete</Button></div></Dialog>}
    </section>
  );
}
