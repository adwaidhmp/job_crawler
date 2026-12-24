import { useQuery } from "@tanstack/react-query";
import { Check, ChevronDown, Plus, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { api } from "../services/api";
import type { SkillGroup } from "../types/api";

interface Props { id: string; value: string[]; onChange: (value: string[]) => void; max?: number; "aria-describedby"?: string; "aria-invalid"?: boolean }
interface Item { key: string; label: string; names: string[]; group?: string; custom?: boolean }

const NONE: SkillGroup[] = [];
const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

/** "python fast api ml" → Python, FastAPI, Machine Learning. Null unless every word belongs to a listed skill. */
export function readSkills(text: string, known: Map<string, string>): string[] | null {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const found: string[] = [];
  for (let i = 0; i < words.length;) {
    let size = Math.min(4, words.length - i);
    while (size > 0 && !known.has(words.slice(i, i + size).join(" "))) size--;
    if (!size) return null;
    found.push(known.get(words.slice(i, i + size).join(" "))!);
    i += size;
  }
  return found.length ? [...new Set(found)] : null;
}

/** A searchable list where several skills can be ticked. Skills that are not listed can be typed in. */
export function SkillPicker({ id, value, onChange, max = 40, ...aria }: Props) {
  const { data: groups = NONE, isError } = useQuery({ queryKey: ["skills"], queryFn: api.skills, staleTime: Infinity });
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);

  const known = useMemo(() => {
    const names = new Map<string, string>();
    for (const g of groups) for (const s of g.skills) for (const alias of s.aliases) names.set(alias.toLowerCase(), s.name);
    for (const g of groups) for (const s of g.skills) names.set(s.name.toLowerCase(), s.name);
    return names;
  }, [groups]);
  const read = (raw: string) => raw.split(",").map((t) => t.trim().replace(/\s+/g, " ")).filter(Boolean).flatMap((t) => readSkills(t, known) ?? [t]);
  const has = (name: string) => value.some((v) => same(v, name));
  const merge = (names: string[]) => names.reduce<string[]>((all, n) => (all.some((v) => same(v, n)) || all.length >= max ? all : [...all, n]), []);

  // Earlier searches may hold several skills typed as one. Show them separately.
  useEffect(() => {
    const clean = merge(value.flatMap((v) => readSkills(v, known) ?? [v]));
    if (known.size && clean.join("\n") !== value.join("\n")) onChange(clean);
  }, [known]); // eslint-disable-line react-hooks/exhaustive-deps

  const query = text.trim().toLowerCase();
  const items = useMemo<Item[]>(() => {
    const all = groups.flatMap((g) => g.skills.map((s) => ({ key: s.name, label: s.name, names: [s.name], group: g.name, terms: [s.name, ...s.aliases].map((t) => t.toLowerCase()) })));
    if (!query) return all;
    const rank = (terms: string[]) => (terms.includes(query) ? 0 : terms[0]?.startsWith(query) ? 1 : terms.some((t) => t.split(/[\s/]/).some((w) => w.startsWith(query))) ? 2 : terms.some((t) => t.includes(query)) ? 3 : 9);
    const found: Item[] = all.map((s) => ({ s, r: rank(s.terms) })).filter((x) => x.r < 9).sort((a, b) => a.r - b.r).map(({ s }) => ({ ...s, group: undefined }));
    if (!known.has(query)) {
      const names = read(text);
      if (names.length) found.push({ key: "+", label: `Add ${names.join(", ")}`, names, custom: true });
    }
    return found;
  }, [groups, known, query, text]); // eslint-disable-line react-hooks/exhaustive-deps
  const current = active ?? (query && items.length ? 0 : null);
  const highlighted = current === null ? undefined : items[current];
  const full = value.length >= max;

  useEffect(() => {
    if (open && active !== null) list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView?.({ block: "nearest" });
  }, [active, open]);

  function add(names: string[]) {
    const next = merge([...value, ...names]);
    if (next.length !== value.length) onChange(next);
    setText("");
    setActive(null);
  }
  const remove = (name: string) => onChange(value.filter((v) => !same(v, name)));
  function choose(item: Item) {
    if (item.custom || !has(item.label)) add(item.names);
    else remove(item.label);
  }
  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) return setOpen(true);
      if (items.length) setActive(current === null ? (event.key === "ArrowDown" ? 0 : items.length - 1) : (current + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length);
    } else if (event.key === "Enter" && open && highlighted) {
      event.preventDefault();
      // Typing a skill that is already chosen keeps it; only a deliberate move to it takes it off.
      if (active === null) add(highlighted.names);
      else choose(highlighted);
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
    } else if (event.key === "Backspace" && !text && value.length) onChange(value.slice(0, -1));
  }
  function onBlur() {
    setOpen(false);
    setActive(null);
    // Nothing typed is lost, except the start of a listed skill that was only typed to find it.
    if (query && (known.has(query) || !items.some((i) => !i.custom))) add(read(text));
    else setText("");
  }

  return (
    <div className="relative">
      <div className="field flex flex-wrap items-center gap-1.5 pr-9 focus-within:border-accent" onMouseDown={(e) => { if (e.target === e.currentTarget) { e.preventDefault(); input.current?.focus(); setOpen(true); } }}>
        {value.map((name) => (
          <span key={name} className="inline-flex items-center gap-0.5 rounded-md bg-accent-soft py-0.5 pr-0.5 pl-2 text-[0.8125rem]">
            {name}
            <button type="button" aria-label={`Remove ${name}`} onClick={() => remove(name)} className="rounded p-1 text-ink-2 hover:text-ink"><X className="size-3" aria-hidden /></button>
          </span>
        ))}
        <input ref={input} id={id} role="combobox" aria-expanded={open} aria-controls={`${id}-list`} aria-autocomplete="list" aria-activedescendant={open && current !== null ? `${id}-${current}` : undefined} {...aria}
          value={text} autoComplete="off" placeholder={value.length ? "Add more" : "Choose or search skills"} onKeyDown={onKeyDown} onBlur={onBlur} onFocus={() => setOpen(true)} onClick={() => setOpen(true)}
          onChange={(e) => { setOpen(true); setActive(null); if (e.target.value.includes(",")) add(read(e.target.value)); else setText(e.target.value); }} className="min-w-24 flex-1 bg-transparent outline-none" />
        <button type="button" tabIndex={-1} aria-label={open ? "Close the skill list" : "Open the skill list"} className="absolute top-1.5 right-1.5 rounded p-1.5 text-ink-2 hover:text-ink"
          onMouseDown={(e) => { e.preventDefault(); if (open) setOpen(false); else { input.current?.focus(); setOpen(true); } }}>
          <ChevronDown className={`size-4 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden />
        </button>
      </div>
      {open && (
        // Pressing the mouse here must not take the focus from the field, or the list would close.
        <div className="absolute inset-x-0 top-full z-20 mt-1 overflow-hidden rounded-lg border bg-surface shadow-lg" onMouseDown={(e) => e.preventDefault()}>
          <div ref={list} id={`${id}-list`} role="listbox" aria-multiselectable="true" aria-label="Skills" className="max-h-72 overflow-y-auto p-1">
            {items.map((item, index) => {
              const chosen = !item.custom && has(item.label);
              return (
                <div key={`${item.group}-${item.key}`} role="presentation">
                  {item.group && item.group !== items[index - 1]?.group && <p role="presentation" className="px-2.5 pt-3 pb-1 text-xs font-medium text-ink-3">{item.group}</p>}
                  <div id={`${id}-${index}`} data-index={index} role="option" aria-selected={chosen} aria-disabled={full && !chosen} onClick={() => choose(item)}
                    className={`flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-2 text-sm hover:bg-raised aria-disabled:opacity-50 ${index === current ? "bg-raised" : ""}`}>
                    {item.custom ? <Plus className="size-4 shrink-0 text-accent" aria-hidden />
                      : <span className={`grid size-4 shrink-0 place-items-center rounded border ${chosen ? "border-accent bg-accent text-accent-ink" : "border-line-strong"}`} aria-hidden>{chosen && <Check className="size-3" strokeWidth={3} />}</span>}
                    {item.label}
                  </div>
                </div>
              );
            })}
            {items.length === 0 && <p className="px-2.5 py-2 text-sm text-ink-2">{isError ? "The skill list could not be loaded. You can still type skills." : "Loading skills…"}</p>}
          </div>
          {value.length > 0 && (
            <div className="flex items-center justify-between border-t px-3 py-2 text-[0.8125rem] text-ink-2">
              <span>{value.length} chosen{full && ", the most you can add"}</span>
              <button type="button" tabIndex={-1} onClick={() => onChange([])} className="font-medium text-accent hover:underline">Clear all</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
