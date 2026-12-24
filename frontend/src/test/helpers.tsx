import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { AuthProvider } from "../contexts/AuthContext";
import { ToastProvider } from "../contexts/ToastContext";
import type { AccountProfile, Application, Criteria, Job, JobPage, Search, User } from "../types/api";

export const criteria: Criteria = {
  role: "Python Backend Developer", experience: "0-1", skills: ["Python"], locations: ["India"], work_modes: [], employment_types: [], expected_salary: null, salary_currency: "INR",
  posted_within_days: null, industries: [], excluded_companies: [],
};
export const user: User = { id: 1, email: "me@example.com", name: "Me", notification_preferences: { new_match: false, high_match: true, saved_search: true, expiring: true, search_failed: true } };

export const profile = (overrides: Partial<AccountProfile> = {}): AccountProfile => ({
  name: "Me", contact_email: null, phone: null, city: null, linkedin_url: null, github_url: null, portfolio_url: null, role: "", experience: null, skills: [], locations: [], work_modes: [], employment_types: [], ...overrides,
});

export const job = (overrides: Partial<Job> = {}): Job => ({
  id: 7, title: "Backend Developer", company: "Acme", company_logo: null, location: "Pune, India", remote_scope: null, work_mode: "hybrid", employment_type: "full_time", seniority: null,
  experience_min: 1, experience_max: 2, salary_min: 800000, salary_max: 1200000, salary_currency: "INR", salary_period: "year", apply_url: "https://acme.example/apply", posted_at: "2026-12-20T00:00:00Z",
  expires_at: null, first_seen_at: "2026-12-21T00:00:00Z", last_seen_at: "2026-12-21T00:00:00Z", status: "active", expired_reason: null,
  sources: [{ source_key: "lever", source_name: "Lever", url: "https://jobs.lever.co/acme/1", apply_url: "https://acme.example/apply", is_open: true, last_seen_at: "2026-12-21T00:00:00Z" }],
  match: {
    profile_id: 3, score: 82, band: "strong", method: "rules", model: null, matched_skills: ["Python"], missing_skills: ["Kafka"], explanation: "Fits the role.", concerns: ["Not stated: salary."],
    recommended_action: "Review the posting and apply", updated_at: "2026-12-21T00:00:00Z",
    breakdown: [{ key: "skills", label: "Skills", weight: 35, score: 80, status: "match", detail: "Matches Python." }, { key: "experience", label: "Experience", weight: 25, score: null, status: "unknown", detail: "Not stated." }],
  },
  is_new: true, is_saved: false, application_status: null, contacts: { status: "none", website: null, website_guessed: false, checked_at: null, items: [] }, ...overrides,
});

export const search = (overrides: Partial<Search> = {}): Search => ({
  id: 5, profile_id: 3, profile_saved: false, trigger: "manual", status: "partial", criteria, listings_scanned: 1500, jobs_found: 40, jobs_new: 12, jobs_relevant: 9, jobs_high_match: 4, jobs_ai_analyzed: 0,
  ai_status: "disabled", sources_succeeded: 1, sources_partial: 0, sources_failed: 1, sources_skipped: 1, error: null, created_at: "2026-12-21T00:00:00Z", started_at: "2026-12-21T00:00:00Z", finished_at: "2026-12-21T00:01:00Z",
  sources: [
    { source_key: "lever", name: "Lever", status: "succeeded", listings_scanned: 1500, jobs_kept: 40, jobs_new: 12, message: null, started_at: null, finished_at: null },
    { source_key: "remotive", name: "Remotive", status: "failed", listings_scanned: 0, jobs_kept: 0, jobs_new: 0, message: "remotive.com could not be reached", started_at: null, finished_at: null },
    { source_key: "adzuna", name: "Adzuna", status: "skipped", listings_scanned: 0, jobs_kept: 0, jobs_new: 0, message: "Needs credentials: ADZUNA_APP_ID", started_at: null, finished_at: null }], ...overrides,
});
export const jobPage = (items: Job[]): JobPage => ({ items, total: items.length, next_cursor: null, companies: items.map((j) => j.company) });
export const application = (overrides: Partial<Application> = {}): Application => ({ id: 2, status: "applied", notes: "", applied_on: "2026-12-20", interview_at: null, created_at: "2026-12-20T00:00:00Z", updated_at: "2026-12-20T00:00:00Z", job: job(), ...overrides });

type Handler = (body: any, url: URL) => unknown;
export interface Call { key: string; url: URL; body: any }

/** Replaces fetch. Keys look like "GET /jobs/:id"; a handler may return a Response to control the status. */
export function mockApi(handlers: Record<string, Handler>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init: RequestInit = {}) => {
    const url = new URL(input, "http://localhost");
    const key = `${init.method ?? "GET"} ${url.pathname.replace(/^\/api/, "").replace(/\/\d+/g, "/:id")}`;
    const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body ?? undefined; // files are passed on as they are
    calls.push({ key, url, body });
    const handler = handlers[key];
    if (!handler) throw new Error(`Unexpected request: ${key}`);
    const result = handler(body, url);
    if (result instanceof Response) return result;
    return result === undefined ? new Response(null, { status: 204 }) : Response.json(result);
  }));
  return calls;
}
export const failure = (status: number, detail: string, errors: { field: string; message: string }[] = []) => Response.json({ detail, errors }, { status });

export function renderApp(ui: ReactNode, path = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><ToastProvider><MemoryRouter initialEntries={[path]}><AuthProvider>{ui}</AuthProvider></MemoryRouter></ToastProvider></QueryClientProvider>);
}
