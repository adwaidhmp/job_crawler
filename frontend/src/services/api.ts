import type { AccountProfile, AppConfig, Application, ApplicationStatus, Contacts, Connector, Criteria, JobDetail, JobPage, NotificationPage, NotificationType, Page, Profile, Resume, Schedule, Search, SkillGroup, Source, User } from "../types/api";

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly fields: Record<string, string> = {}) {
    super(message);
  }
}

type Params = Record<string, string | number | boolean | string[] | null | undefined>;

export function queryString(params: Params): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (Array.isArray(value)) value.forEach((v) => query.append(key, v));
    else if (value !== null && value !== undefined && value !== "" && value !== false) query.set(key, String(value));
  }
  const text = query.toString();
  return text ? `?${text}` : "";
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method, credentials: "same-origin",
      headers: body === undefined ? undefined : { "Content-Type": body instanceof File ? "application/octet-stream" : "application/json" },
      body: body === undefined ? undefined : body instanceof File ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The server can’t be reached. Check your connection and try again.", 0);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const fields: Record<string, string> = {};
    for (const e of data?.errors ?? []) fields[String(e.field).replace(/^criteria\./, "")] ??= e.message;
    const fallback = response.status >= 500 ? "The server isn’t responding properly. Try again in a moment." : "The request failed.";
    throw new ApiError(typeof data?.detail === "string" ? data.detail : fallback, response.status, fields);
  }
  return data as T;
}

const get = <T,>(path: string, params: Params = {}) => request<T>("GET", path + queryString(params));

export const api = {
  me: () => get<User>("/auth/me"),
  authOptions: () => get<{ registration_open: boolean }>("/auth/options"),
  login: (body: { email: string; password: string }) => request<{ user: User }>("POST", "/auth/login", body),
  register: (body: { email: string; password: string; name: string }) => request<{ user: User }>("POST", "/auth/register", body),
  logout: () => request<void>("POST", "/auth/logout"),
  setPreferences: (body: Partial<Record<NotificationType, boolean>>) => request<User>("PATCH", "/auth/me/notifications", body),
  accountProfile: () => get<AccountProfile>("/auth/me/profile"),
  saveAccountProfile: (body: AccountProfile) => request<AccountProfile>("PUT", "/auth/me/profile", body),
  resume: () => get<Resume | null>("/auth/me/resume"),
  uploadResume: (file: File) => request<Resume>("PUT", `/auth/me/resume${queryString({ filename: file.name })}`, file),
  deleteResume: () => request<void>("DELETE", "/auth/me/resume"),
  changePassword: (body: { current_password: string; new_password: string }) => request<{ user: User }>("POST", "/auth/me/password", body),

  startSearch: (body: { profile_id: number } | { criteria: Criteria }) => request<Search>("POST", "/search/start", body),
  searches: (limit = 10) => get<Search[]>("/search", { limit }),
  crawlPage: (url: string) => request<Search>("POST", "/search/page", { url }),
  pageCrawls: (limit = 10) => get<Search[]>("/search", { limit, kind: "page" }),
  search: (id: number) => get<Search>(`/search/${id}`),
  searchResults: (id: number, params: Params) => get<JobPage>(`/search/${id}/results`, params),

  jobs: (params: Params) => get<JobPage>("/jobs", params),
  job: (id: number, profileId?: number) => get<JobDetail>(`/jobs/${id}`, { profile_id: profileId }),
  findContacts: (id: number) => request<Contacts>("POST", `/jobs/${id}/contacts`),
  saveJob: (id: number) => request<void>("POST", `/jobs/${id}/save`),
  unsaveJob: (id: number) => request<void>("DELETE", `/jobs/${id}/save`),

  applications: (params: { status?: ApplicationStatus; job_id?: number; cursor?: string } = {}) => get<Page<Application>>("/applications", params),
  createApplication: (body: { job_id: number; status: ApplicationStatus; applied_on?: string }) => request<Application>("POST", "/applications", body),
  updateApplication: (id: number, body: Partial<Pick<Application, "status" | "notes" | "applied_on" | "interview_at">>) => request<Application>("PATCH", `/applications/${id}`, body),
  deleteApplication: (id: number) => request<void>("DELETE", `/applications/${id}`),

  profiles: () => get<Profile[]>("/profiles"),
  createProfile: (body: Criteria & { name: string }) => request<Profile>("POST", "/profiles", body),
  updateProfile: (id: number, body: Partial<Criteria & { name: string }>) => request<Profile>("PATCH", `/profiles/${id}`, body),
  deleteProfile: (id: number) => request<void>("DELETE", `/profiles/${id}`),
  enableMonitoring: (profile_id: number, interval_hours: number) => request<Schedule>("POST", "/monitoring/enable", { profile_id, interval_hours }),
  disableMonitoring: (id: number) => request<void>("DELETE", `/monitoring/${id}`),

  notifications: (cursor?: string) => get<NotificationPage>("/notifications", { cursor }),
  readNotification: (id: number) => request<void>("POST", `/notifications/${id}/read`),
  readAllNotifications: () => request<void>("POST", "/notifications/read-all"),

  skills: () => get<SkillGroup[]>("/skills"),
  sources: () => get<Source[]>("/sources"),
  config: () => get<AppConfig>("/config"),
  connector: () => get<Connector>("/oauth/connections"),
  disconnectApp: (id: number) => request<void>("DELETE", `/oauth/connections/${id}`),
};
