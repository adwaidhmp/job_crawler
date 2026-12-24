import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type { Search } from "../types/api";

export const isRunning = (search: Pick<Search, "status">) => search.status === "queued" || search.status === "crawling" || search.status === "matching";

/** One search, kept live by server-sent events while it runs. Falls back to polling when the stream is not available. */
export function useSearchProgress(id: number | undefined) {
  const client = useQueryClient();
  const [streaming, setStreaming] = useState(false);
  const query = useQuery({
    queryKey: ["search", id], queryFn: () => api.search(id!), enabled: id !== undefined,
    refetchInterval: (q) => (q.state.data && isRunning(q.state.data) && !streaming ? 3000 : false),
  });
  const running = query.data ? isRunning(query.data) : false;

  useEffect(() => {
    if (id === undefined || !running || typeof EventSource === "undefined") return;
    const events = new EventSource(`/api/search/${id}/progress`);
    events.onopen = () => setStreaming(true);
    events.onerror = () => setStreaming(false); // the browser reconnects by itself; polling covers the gap
    events.addEventListener("progress", (event) => client.setQueryData(["search", id], JSON.parse((event as MessageEvent<string>).data) as Search));
    events.addEventListener("done", () => events.close());
    return () => {
      events.close();
      setStreaming(false);
    };
  }, [id, running, client]);

  // New results appear while the search runs, but the list is reloaded at most every two seconds.
  const stamp = query.data ? `${query.data.jobs_found}/${query.data.jobs_ai_analyzed}/${query.data.status}` : "";
  const last = useRef({ stamp: "", at: 0 });
  useEffect(() => {
    if (!stamp || stamp === last.current.stamp) return;
    const first = last.current.stamp === "";
    const refresh = () => {
      last.current = { stamp, at: Date.now() };
      if (!first) void client.invalidateQueries({ queryKey: ["jobs", "search", id] });
    };
    const timer = window.setTimeout(refresh, first ? 0 : Math.max(0, 2000 - (Date.now() - last.current.at)));
    return () => window.clearTimeout(timer);
  }, [stamp, id, client]);

  return query;
}
