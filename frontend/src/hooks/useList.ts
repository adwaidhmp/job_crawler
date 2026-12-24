import { keepPreviousData, useInfiniteQuery, type QueryKey } from "@tanstack/react-query";
import type { Page } from "../types/api";

type Item<P extends Page<{ id: number }>> = P["items"][number];
interface Options<P extends Page<{ id: number }>> { queryKey: QueryKey; load: (cursor?: string) => Promise<P>; keepPrevious?: boolean; refetchEvery?: (items: Item<P>[]) => number | false }

/** A list that grows: each part continues after the last item of the one before it. There are no page numbers. */
export function useList<P extends Page<{ id: number }>>({ queryKey, load, keepPrevious, refetchEvery }: Options<P>) {
  const query = useInfiniteQuery({
    queryKey, queryFn: ({ pageParam }) => load(pageParam), initialPageParam: undefined as string | undefined, getNextPageParam: (last) => last.next_cursor ?? undefined,
    placeholderData: keepPrevious ? keepPreviousData : undefined, refetchInterval: (q) => (q.state.data && refetchEvery ? refetchEvery(q.state.data.pages.flatMap((p) => p.items)) : false),
  });
  // An item whose score or date changes while the list is open can move into a later part. It is shown once.
  const items: Item<P>[] = [...new Map(query.data?.pages.flatMap((p) => p.items).reverse().map((item) => [item.id, item])).values()].reverse();
  return { ...query, first: query.data?.pages[0], items, failed: query.isError && !query.isFetchNextPageError };
}
