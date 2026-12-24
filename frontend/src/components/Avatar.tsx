/** The user's initials in a circle. The name is always written next to it or in the label around it. */
export function Avatar({ name, className = "size-8 text-xs" }: { name: string; className?: string }) {
  const words = name.split("@")[0]!.split(/[\s._-]+/).filter(Boolean);
  const initials = words.length > 1 ? words[0]![0]! + words.at(-1)![0]! : (words[0] ?? "?").slice(0, 1);
  return <span aria-hidden className={`grid shrink-0 place-items-center rounded-full bg-accent-soft font-semibold text-accent uppercase ${className}`}>{initials}</span>;
}
