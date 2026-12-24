import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle, Mail, Phone, RefreshCw, UserSearch } from "lucide-react";
import { useToast } from "../contexts/ToastContext";
import { api } from "../services/api";
import type { Contact, Job } from "../types/api";
import { safeUrl } from "../utils/format";
import { Badge, Button } from "./ui";

type WithContacts = Pick<Job, "id" | "title" | "company" | "contacts">;
export const isSearching = (job: Pick<Job, "contacts">) => job.contacts.status === "searching";
const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; } };

function useFindContacts(job: WithContacts) {
  const client = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: () => api.findContacts(job.id), onError: (error: Error) => toast(error.message, "error"),
    onSuccess: () => Promise.all([client.invalidateQueries({ queryKey: ["jobs"] }), client.invalidateQueries({ queryKey: ["job", job.id] })]),
  });
}

function ContactLink({ contact }: { contact: Contact }) {
  const email = contact.kind === "email";
  const Icon = email ? Mail : Phone;
  return (
    <a href={email ? `mailto:${contact.value}` : `tel:${contact.value.replace(/[^\d+]/g, "")}`} className="inline-flex min-w-0 items-center gap-1.5 font-medium text-accent hover:underline">
      <Icon className="size-3.5 shrink-0" aria-hidden /><span className="sr-only">{email ? "Email" : "Phone"}</span>{" "}<span className="break-all">{contact.value}</span>
    </a>
  );
}

const Searching = () => <span role="status" className="inline-flex items-center gap-1.5 text-ink-2"><LoaderCircle className="size-3.5 animate-spin" aria-hidden />Looking for HR contacts on the company’s website</span>;

/** On a job card: the best contacts only. */
export function ContactLine({ job }: { job: WithContacts }) {
  const find = useFindContacts(job);
  const { status, items } = job.contacts;
  const hr = items.filter((c) => c.hr);
  const shown = [(hr.length ? hr : items).find((c) => c.kind === "email"), hr.find((c) => c.kind === "phone") ?? items.find((c) => c.kind === "phone")].filter((c) => c !== undefined);
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[0.8125rem]">
      {shown.length > 0 && <span className="text-ink-3">{hr.length ? "HR contact" : "Company contact"}</span>}
      {shown.map((c) => <span key={c.value} className="inline-flex items-center gap-1.5"><ContactLink contact={c} />{hr.length > 0 && !c.hr && <span className="text-ink-3">(general)</span>}</span>)}
      {status === "searching" ? <Searching /> : shown.length > 0 ? null : status === "done" ? <span className="text-ink-3">No HR contact published</span>
        : <Button size="sm" variant="ghost" icon={UserSearch} className="-ml-2.5" loading={find.isPending} onClick={() => find.mutate()} aria-label={`Find HR contact for ${job.title} at ${job.company}`}>{status === "failed" ? "Try again to find an HR contact" : "Find HR contact"}</Button>}
    </div>
  );
}

/** On the job page: everything that was found, and where. */
export function ContactPanel({ job }: { job: WithContacts }) {
  const find = useFindContacts(job);
  const { status, items, website, website_guessed: guessed } = job.contacts;
  const site = safeUrl(website);
  return (
    <section aria-labelledby="contacts" className="panel p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="contacts" className="font-semibold">HR and company contacts</h2>
        {status !== "searching" && <Button size="sm" icon={status === "none" ? UserSearch : RefreshCw} loading={find.isPending} onClick={() => find.mutate()}>{status === "none" ? "Search the company’s website" : "Search again"}</Button>}
      </div>
      {items.length > 0 && (
        <ul className="mt-3 space-y-2 text-sm">
          {items.map((c) => (
            <li key={c.value} className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <ContactLink contact={c} /><Badge tone={c.hr ? "good" : "neutral"}>{c.hr ? "HR" : "General"}</Badge>
              <span className="text-[0.8125rem] text-ink-3">{c.page ? <>from <a href={safeUrl(c.page)} target="_blank" rel="noopener" className="underline hover:text-ink">{host(c.page)}</a></> : "from the job posting"}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 space-y-1 text-sm text-ink-2">
        {status === "searching" && <p><Searching /></p>}
        {status === "failed" && <p>The company’s website could not be read.</p>}
        {status === "done" && !site && <p>We could not find the company’s own website.</p>}
        {status === "done" && site && !items.some((c) => c.page) && <p>No email address or phone number was found on <a href={site} target="_blank" rel="noopener" className="underline hover:text-ink">{host(site)}</a>.</p>}
        {site && guessed && <p>We found <a href={site} target="_blank" rel="noopener" className="underline hover:text-ink">{host(site)}</a> from the company’s name. Check that it is the right company before you write.</p>}
      </div>
    </section>
  );
}
