import { X } from "lucide-react";
import { useState, type KeyboardEvent } from "react";

interface Props { id: string; value: string[]; onChange: (value: string[]) => void; placeholder?: string; suggestions?: string[]; max?: number; "aria-describedby"?: string; "aria-invalid"?: boolean }

export function TagInput({ id, value, onChange, placeholder, suggestions = [], max = 40, ...aria }: Props) {
  const [text, setText] = useState("");
  const has = (tag: string) => value.some((v) => v.toLowerCase() === tag.toLowerCase());

  function add(raw: string) {
    const tags = raw.split(",").map((t) => t.trim()).filter(Boolean);
    const next = [...value];
    for (const tag of tags) if (!next.some((v) => v.toLowerCase() === tag.toLowerCase()) && next.length < max) next.push(tag);
    if (next.length !== value.length) onChange(next);
    setText("");
  }
  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if ((event.key === "Enter" || event.key === ",") && text.trim()) {
      event.preventDefault();
      add(text);
    } else if (event.key === "Backspace" && !text && value.length) onChange(value.slice(0, -1));
  }
  const open = suggestions.filter((s) => !has(s));
  return (
    <div>
      <div className="field flex flex-wrap items-center gap-1.5 focus-within:border-accent">
        {value.map((tag) => (
          <span key={tag} className="inline-flex items-center gap-0.5 rounded-md bg-accent-soft py-0.5 pr-0.5 pl-2 text-[0.8125rem]">
            {tag}
            <button type="button" aria-label={`Remove ${tag}`} onClick={() => onChange(value.filter((v) => v !== tag))} className="rounded p-1 text-ink-2 hover:text-ink"><X className="size-3" aria-hidden /></button>
          </span>
        ))}
        {/* Text left in the box is kept when the user moves on, so nothing typed is lost. */}
        <input id={id} value={text} onKeyDown={onKeyDown} onBlur={() => text.trim() && add(text)} placeholder={value.length ? "" : placeholder} autoComplete="off" {...aria}
          onChange={(e) => (e.target.value.includes(",") ? add(e.target.value) : setText(e.target.value))} className="min-w-24 flex-1 bg-transparent outline-none" />
      </div>
      {open.length > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1">
          {open.map((s) => <button key={s} type="button" onClick={() => add(s)} className="text-[0.8125rem] text-accent hover:underline">Add {s}</button>)}
        </div>
      )}
    </div>
  );
}
