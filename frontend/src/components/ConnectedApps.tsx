import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useToast } from "../contexts/ToastContext";
import { api } from "../services/api";
import { ago, date } from "../utils/format";
import { Button } from "./ui";

/** The address to add in Claude, and the apps that can use this account. */
export function ConnectedApps() {
  const toast = useToast();
  const client = useQueryClient();
  const connector = useQuery({ queryKey: ["connector"], queryFn: api.connector });
  const disconnect = useMutation({ mutationFn: api.disconnectApp, onSuccess: () => client.invalidateQueries({ queryKey: ["connector"] }), onError: (e) => toast(e.message, "error") });
  const url = connector.data?.url;
  const copy = () => navigator.clipboard.writeText(url!).then(() => toast("Address copied"), () => toast("Select the address and copy it yourself.", "error"));
  return (
    <section className="panel p-5"><h2 className="font-semibold">Claude</h2>
      {connector.error ? <p role="alert" className="mt-1 text-sm text-bad">{connector.error.message}</p> : !connector.data ? <p className="mt-1 text-sm text-ink-2">Loading</p> : url ? (
        <><p className="mt-1 max-w-[70ch] text-sm text-ink-2">To use this app from Claude, open Settings → Connectors in Claude, add a custom connector and paste this address.</p>
          <div className="mt-3 flex flex-wrap items-center gap-2"><code className="rounded-lg bg-raised px-3 py-2 text-sm break-all select-all">{url}</code><Button onClick={copy}>Copy</Button></div></>
      ) : <p className="mt-1 max-w-[70ch] text-sm text-ink-2">Not available yet. To use this app from Claude, set PUBLIC_URL on the server.</p>}
      {Boolean(connector.data?.connections.length) && <ul className="mt-4" aria-label="Connected apps">{connector.data!.connections.map((c) => (
        <li key={c.id} className="flex items-center justify-between gap-3 border-t py-3 last:pb-0"><div><span className="block text-sm font-medium break-words">{c.name}</span>
          <span className="block text-[0.8125rem] text-ink-2">Connected {date(c.created_at)}, last active {ago(c.last_used_at)}</span></div>
          <Button size="sm" aria-label={`Disconnect ${c.name}`} loading={disconnect.isPending && disconnect.variables === c.id} onClick={() => disconnect.mutate(c.id)}>Disconnect</Button></li>))}</ul>}
    </section>
  );
}
