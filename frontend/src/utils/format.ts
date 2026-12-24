import type { ApplicationStatus, EmploymentType, ExperienceLevel, Job, Match, WorkMode } from "../types/api";

export const EXPERIENCE: Record<ExperienceLevel, string> = {
  fresher: "Fresher", "0-1": "0–1 years", "1-2": "1–2 years", "2-3": "2–3 years", "3-5": "3–5 years", "5-8": "5–8 years", "8+": "8+ years",
};
export const WORK_MODE: Record<WorkMode, string> = { remote: "Remote", hybrid: "Hybrid", onsite: "On-site" };
export const EMPLOYMENT: Record<EmploymentType, string> = { full_time: "Full-time", part_time: "Part-time", contract: "Contract", internship: "Internship", temporary: "Temporary" };
export const APPLICATION: Record<ApplicationStatus, string> = {
  interested: "Interested", saved: "Saved", applied: "Applied", interview: "Interview", offer: "Offer", rejected: "Rejected", not_interested: "Not interested",
};
export const BAND: Record<Match["band"], string> = { excellent: "Excellent match", strong: "Strong match", potential: "Potential match", low: "Low match" };
export const CURRENCIES = ["INR", "USD", "EUR", "GBP", "CAD", "AUD", "SGD", "AED"];

export const plural = (count: number, one: string, many = `${one}s`) => `${count.toLocaleString()} ${count === 1 ? one : many}`;

export function salary(job: Pick<Job, "salary_min" | "salary_max" | "salary_currency" | "salary_period">): string | null {
  const { salary_min: min, salary_max: max, salary_currency: currency, salary_period: period } = job;
  if (!currency || (min === null && max === null)) return null;
  const format = (value: number) => {
    try {
      return new Intl.NumberFormat(currency === "INR" ? "en-IN" : "en-US", { style: "currency", currency, maximumFractionDigits: value < 200 ? 2 : 0, minimumFractionDigits: 0 }).format(value);
    } catch {
      return `${currency} ${value.toLocaleString()}`;
    }
  };
  const range = min !== null && max !== null && min !== max ? `${format(min)}–${format(max)}` : min !== null && max === null ? `From ${format(min)}` : min === null ? `Up to ${format(max!)}` : format(min);
  return period ? `${range} per ${period}` : range;
}

export function experience(job: Pick<Job, "experience_min" | "experience_max">): string | null {
  const { experience_min: min, experience_max: max } = job;
  if (min === null) return null;
  if (max === null) return min === 0 ? "No experience needed" : `${min}+ years`;
  if (min === max) return min === 0 ? "No experience needed" : `${min} years`;
  return `${min}–${max} years`;
}

export function ago(value: string, now = Date.now()): string {
  const minutes = Math.round((now - new Date(value).getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${plural(minutes, "minute")} ago`;
  if (minutes < 1440) return `${plural(Math.round(minutes / 60), "hour")} ago`;
  const days = Math.round(minutes / 1440);
  return days < 31 ? `${plural(days, "day")} ago` : date(value);
}

export const date = (value: string) => new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
export const dateTime = (value: string) => new Date(value).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

/** Today's date as YYYY-MM-DD in the user's own time zone. */
export function today(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

/** ISO timestamp → value for <input type="datetime-local">. */
export function toLocalInput(value: string | null): string {
  if (!value) return "";
  const local = new Date(value);
  return new Date(local.getTime() - local.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

/** Job data comes from outside, so a link is only used when it really is a web address. */
export const safeUrl = (value: string | null | undefined) => (value && /^https?:\/\//i.test(value) ? value : undefined);
