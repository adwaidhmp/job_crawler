export type ExperienceLevel = "fresher" | "0-1" | "1-2" | "2-3" | "3-5" | "5-8" | "8+";
export type WorkMode = "remote" | "hybrid" | "onsite";
export type EmploymentType = "full_time" | "part_time" | "contract" | "internship" | "temporary";
export type ApplicationStatus = "interested" | "saved" | "applied" | "interview" | "rejected" | "offer" | "not_interested";
export type SearchStatus = "queued" | "crawling" | "matching" | "completed" | "partial" | "failed";
export type RunStatus = "pending" | "running" | "succeeded" | "partial" | "failed" | "skipped";
export type SortKey = "match" | "newest" | "experience" | "salary" | "company";
export type NotificationType = "new_match" | "high_match" | "saved_search" | "expiring" | "search_failed";

export interface Criteria {
  role: string;
  experience: ExperienceLevel;
  skills: string[];
  locations: string[];
  work_modes: WorkMode[];
  employment_types: EmploymentType[];
  expected_salary: number | null;
  salary_currency: string;
  posted_within_days: number | null;
  industries: string[];
  excluded_companies: string[];
}

export interface User { id: number; email: string; name: string; notification_preferences: Record<NotificationType, boolean> }

export interface AccountProfile {
  name: string; contact_email: string | null; phone: string | null; city: string | null; linkedin_url: string | null; github_url: string | null; portfolio_url: string | null;
  role: string; experience: ExperienceLevel | null; skills: string[]; locations: string[]; work_modes: WorkMode[]; employment_types: EmploymentType[];
}

export interface Resume { filename: string; size: number; uploaded_at: string }

export interface SourceRun {
  source_key: string; name: string; status: RunStatus; listings_scanned: number; jobs_kept: number; jobs_new: number;
  message: string | null; started_at: string | null; finished_at: string | null;
}

export interface Search {
  id: number; profile_id: number; profile_saved: boolean; trigger: "manual" | "scheduled" | "page"; status: SearchStatus;
  criteria: Criteria & { name?: string; page_url?: string };
  listings_scanned: number; jobs_found: number; jobs_new: number; jobs_relevant: number; jobs_high_match: number; jobs_ai_analyzed: number;
  ai_status: "pending" | "used" | "partial" | "unavailable" | "disabled" | "not_needed";
  sources_succeeded: number; sources_partial: number; sources_failed: number; sources_skipped: number;
  sources: SourceRun[]; error: string | null; created_at: string; started_at: string | null; finished_at: string | null;
}

export interface MatchComponent { key: string; label: string; weight: number; score: number | null; status: "match" | "partial" | "mismatch" | "unknown"; detail: string }

export interface Match {
  profile_id: number; score: number; band: "excellent" | "strong" | "potential" | "low"; method: "ai" | "rules"; model: string | null;
  breakdown: MatchComponent[]; matched_skills: string[]; missing_skills: string[]; explanation: string; concerns: string[];
  recommended_action: string; updated_at: string;
}

export interface SourceLink { source_key: string; source_name: string; url: string; apply_url: string; is_open: boolean; last_seen_at: string }

/** hr: published for hiring, not a general address. page: where it is published; null means in the job posting itself. */
export interface Contact { kind: "email" | "phone"; value: string; hr: boolean; page: string | null }
export interface Contacts { status: "none" | "searching" | "done" | "failed"; website: string | null; website_guessed: boolean; checked_at: string | null; items: Contact[] }

export interface Job {
  id: number; title: string; company: string; company_logo: string | null; location: string | null; remote_scope: string | null;
  work_mode: WorkMode | null; employment_type: EmploymentType | null; seniority: string | null;
  experience_min: number | null; experience_max: number | null;
  salary_min: number | null; salary_max: number | null; salary_currency: string | null; salary_period: string | null;
  apply_url: string; posted_at: string | null; expires_at: string | null; first_seen_at: string; last_seen_at: string;
  status: "active" | "expired"; expired_reason: string | null; sources: SourceLink[]; match: Match | null;
  is_new: boolean; is_saved: boolean; application_status: ApplicationStatus | null; contacts: Contacts;
}

export interface JobDetail extends Job {
  description: string; company_url: string | null; category: string | null; education: string | null;
  required_skills: string[]; preferred_skills: string[]; mentioned_skills: string[];
}

/** next_cursor continues the list after its last item; null at the end. */
export interface Page<T> { items: T[]; total: number; next_cursor: string | null }
export interface JobPage extends Page<Job> { companies: string[] }

export interface Schedule { interval_hours: 6 | 12 | 24; enabled: boolean; next_run_at: string; last_run_at: string | null }
export interface Profile { id: number; name: string; criteria: Criteria; schedule: Schedule | null; last_search_id: number | null; created_at: string; updated_at: string }

export interface Application {
  id: number; status: ApplicationStatus; notes: string; applied_on: string | null; interview_at: string | null;
  created_at: string; updated_at: string; job: Job;
}

export interface AppNotification { id: number; type: NotificationType; title: string; body: string; job_id: number | null; session_id: number | null; read_at: string | null; created_at: string }
export interface NotificationPage extends Page<AppNotification> { unread: number }

export interface Source {
  key: string; name: string; homepage: string; kind: string; access_notes: string; available: boolean; reason: string | null; credentials: string[];
  last_success_at: string | null; last_failure_at: string | null; last_error: string | null; consecutive_failures: number;
}

export interface AppConfig { ai_enabled: boolean; ai_model: string | null; ai_max_jobs_per_search: number; weights: Record<string, number>; relevant_threshold: number; high_threshold: number }

export interface Connector { url: string | null; connections: { id: number; name: string; created_at: string; last_used_at: string }[] }

export interface SkillGroup { name: string; skills: { name: string; aliases: string[] }[] }
