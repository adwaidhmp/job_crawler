import { Button } from "./ui";

interface Props { list: { hasNextPage: boolean; isFetchingNextPage: boolean; isFetchNextPageError: boolean; error: Error | null; fetchNextPage: () => unknown }; className?: string }

export function ShowMore({ list, className = "mt-4" }: Props) {
  if (!list.hasNextPage) return null;
  return (
    <div className={`text-center ${className}`}>
      {list.isFetchNextPageError && <p role="alert" className="mb-2 text-sm text-bad">{list.error?.message}</p>}
      <Button loading={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>Show more</Button>
    </div>
  );
}
