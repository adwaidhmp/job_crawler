import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useList } from "../hooks/useList";
import { api } from "../services/api";
import type { AppNotification } from "../types/api";
import { ago } from "../utils/format";
import { ShowMore } from "./ShowMore";
import { Button } from "./ui";

export function NotificationsMenu() {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const client = useQueryClient();
  const navigate = useNavigate();
  const list = useList({ queryKey: ["notifications"], load: api.notifications, refetchEvery: () => 60_000 });
  const refresh = () => client.invalidateQueries({ queryKey: ["notifications"] });
  const readAll = useMutation({ mutationFn: api.readAllNotifications, onSuccess: refresh });
  const read = useMutation({ mutationFn: api.readNotification, onSuccess: refresh });

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onPointer); document.removeEventListener("keydown", onKey); };
  }, [open]);

  function follow(item: AppNotification) {
    if (!item.read_at) read.mutate(item.id);
    setOpen(false);
    if (item.job_id) void navigate(`/jobs/${item.job_id}`);
    else if (item.session_id) void navigate(`/searches/${item.session_id}`);
  }
  const unread = list.first?.unread ?? 0;
  return (
    <div ref={box} className="relative">
      <button type="button" aria-expanded={open} aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"} onClick={() => setOpen(!open)} className="relative grid size-10 place-items-center rounded-lg text-ink-2 hover:bg-raised hover:text-ink">
        <Bell className="size-[1.125rem]" aria-hidden />
        {unread > 0 && <span aria-hidden className="absolute top-1 right-1 grid h-4 min-w-4 place-items-center rounded-full bg-bad px-1 text-[0.625rem] font-semibold text-bg tabular-nums">{unread > 99 ? "99+" : unread}</span>}
      </button>
      {open && (
        <div className="absolute right-0 z-30 mt-1 w-[min(24rem,calc(100vw-2rem))] rounded-xl border bg-surface shadow-xl">
          <div className="flex items-center justify-between border-b px-4 py-2.5"><h2 className="font-semibold">Notifications</h2>{unread > 0 && <Button size="sm" variant="ghost" onClick={() => readAll.mutate()}>Mark all as read</Button>}</div>
          {list.items.length ? (
            <div className="max-h-96 overflow-y-auto"><ul>
              {list.items.map((n) => (
                <li key={n.id} className="not-first:border-t">
                  <button type="button" onClick={() => follow(n)} className="block w-full px-4 py-3 text-left text-sm hover:bg-raised">
                    <span className={n.read_at ? "text-ink-2" : "font-medium"}>{!n.read_at && <span className="sr-only">Unread: </span>}{n.title}</span>
                    <span className="mt-0.5 block text-[0.8125rem] text-ink-3">{n.body} {ago(n.created_at)}</span>
                  </button>
                </li>
              ))}
            </ul><ShowMore list={list} className="border-t p-3" /></div>
          ) : <p className="px-4 py-8 text-center text-sm text-ink-2">Nothing yet. Turn on automatic searches for a saved search, and new matches will show up here.</p>}
        </div>
      )}
    </div>
  );
}
