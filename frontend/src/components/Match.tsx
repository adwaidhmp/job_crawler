import { CircleHelp } from "lucide-react";
import type { Match, MatchComponent } from "../types/api";
import { BAND } from "../utils/format";

const COLOR: Record<Match["band"], string> = { excellent: "text-good", strong: "text-good", potential: "text-warn", low: "text-ink-3" };

export function Score({ match, large = false }: { match: Match; large?: boolean }) {
  return (
    <div className={COLOR[match.band]}>
      <div className={`font-semibold tracking-tight tabular-nums ${large ? "text-4xl" : "text-2xl"}`}>{match.score}<span className={large ? "text-xl" : "text-sm"}>%</span></div>
      <div className="text-xs font-medium whitespace-nowrap">{BAND[match.band]}</div>
    </div>
  );
}

const BAR: Record<MatchComponent["status"], string> = { match: "bg-good", partial: "bg-warn", mismatch: "bg-bad", unknown: "bg-transparent" };

export function Breakdown({ match }: { match: Match }) {
  return (
    <ul className="space-y-4">
      {match.breakdown.map((part) => (
        <li key={part.key}>
          <div className="flex items-baseline justify-between gap-3 text-sm">
            <span className="font-medium">{part.label} <span className="font-normal text-ink-3">{part.weight}% of the score</span></span>
            <span className="tabular-nums">{part.score === null ? <span className="inline-flex items-center gap-1 text-ink-3"><CircleHelp className="size-3.5" aria-hidden />Unknown</span> : `${part.score}%`}</span>
          </div>
          <div className={`mt-1.5 h-1.5 overflow-hidden rounded-full ${part.score === null ? "border border-dashed border-line-strong" : "bg-raised"}`} aria-hidden>
            <div className={`h-full rounded-full ${BAR[part.status]}`} style={{ width: `${part.score ?? 0}%` }} />
          </div>
          <p className="mt-1.5 text-[0.8125rem] text-ink-2">{part.detail}</p>
        </li>
      ))}
    </ul>
  );
}

export const methodText = (match: Match) => (match.method === "ai" ? `AI analysis${match.model ? ` (${match.model})` : ""}` : "Rule-based analysis, without AI");
