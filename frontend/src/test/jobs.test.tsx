import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { JobCard } from "../components/JobCard";
import type { JobDetail } from "../types/api";
import { ago, experience, salary, safeUrl } from "../utils/format";
import { application, failure, job, jobPage, mockApi, renderApp, user } from "./helpers";

beforeEach(() => { window.scrollTo = vi.fn(); HTMLDialogElement.prototype.showModal ??= function () { this.open = true; }; HTMLDialogElement.prototype.close ??= function () { this.open = false; }; });
afterEach(() => vi.unstubAllGlobals());
const base = {
  "GET /auth/me": () => user, "GET /notifications": () => ({ items: [], total: 0, unread: 0, next_cursor: null }),
  "GET /sources": () => [{ key: "lever", name: "Lever", available: true }, { key: "adzuna", name: "Adzuna", available: false }],
};

test("a job card shows the facts, the match and working links", () => {
  mockApi(base);
  renderApp(<JobCard job={job()} />);
  const card = screen.getByRole("article");
  expect(card).toHaveTextContent("82%Strong match");
  expect(card).toHaveTextContent("₹8,00,000–₹12,00,000 per year");
  expect(within(card).getByText("Kafka")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Apply on site" })).toHaveAttribute("href", "https://acme.example/apply");
  // Remote OK and others require followed links back to the source.
  expect(within(card).getByRole("link", { name: "Lever" }).getAttribute("rel")).not.toContain("nofollow");
});

test("missing facts are called not stated, and unsafe links are removed", () => {
  mockApi(base);
  renderApp(<JobCard job={job({ experience_min: null, salary_min: null, salary_max: null, work_mode: null, employment_type: null, posted_at: null, apply_url: "javascript:alert(1)" })} />);
  expect(screen.getAllByText("not stated")).toHaveLength(4);
  expect(screen.getByText(/Posting date not stated/)).toBeInTheDocument();
  expect(screen.getByText("Apply on site").closest("a")).not.toHaveAttribute("href");
});

test("filters and sorting are sent to the server and kept in the address", async () => {
  const calls = mockApi({ ...base, "GET /jobs": (_, url) => jobPage(url.searchParams.get("q") === "zzz" ? [] : [job()]) });
  renderApp(<App />, "/jobs");
  const last = () => calls.filter((c) => c.key === "GET /jobs").at(-1)!.url.searchParams;
  await screen.findByRole("heading", { name: "Backend Developer" });
  expect(last().get("min_score")).toBe("60");
  await userEvent.selectOptions(screen.getByLabelText("Sort by"), "salary");
  await userEvent.selectOptions(screen.getByLabelText("Match"), "0");
  await userEvent.click(screen.getByRole("button", { name: "Filters (1)" }));
  await userEvent.click(screen.getByLabelText("Remote"));
  await userEvent.click(screen.getByLabelText("Not stated"));
  await userEvent.click(screen.getByLabelText("Lever"));
  expect(screen.queryByLabelText("Adzuna")).not.toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Experience required"), "2");
  await userEvent.type(screen.getByLabelText("Keyword"), "zzz");
  expect(await screen.findByText("No jobs match these filters")).toBeInTheDocument();
  expect(last().get("min_score")).toBeNull();
  expect(last().getAll("work_mode")).toEqual(["remote", "unknown"]);
  expect([last().get("sort"), last().get("source"), last().get("max_experience")]).toEqual(["salary", "lever", "2"]);
  await userEvent.click(screen.getAllByRole("button", { name: "Clear filters" })[0]!);
  await screen.findByRole("heading", { name: "Backend Developer" });
  expect(last().get("q")).toBeNull();
});

test("saving and hiding a job", async () => {
  let current = job();
  const calls = mockApi({
    ...base, "GET /jobs": () => jobPage(current.application_status ? [] : [current]), "POST /jobs/:id/save": () => { current = job({ is_saved: true }); }, "POST /applications": (body) => { current = job({ application_status: body.status }); return application(); },
  });
  renderApp(<App />, "/jobs");
  await userEvent.click(await screen.findByRole("button", { name: "Save" }));
  expect(await screen.findByRole("button", { name: "Saved" })).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(screen.getByRole("button", { name: /Not interested/ }));
  await waitFor(() => expect(screen.queryByRole("article")).not.toBeInTheDocument());
  expect(calls.find((c) => c.key === "POST /applications")?.body).toEqual({ job_id: 7, status: "not_interested" });
});

test("a job can be ticked as applied, and unticked", async () => {
  let entry: ReturnType<typeof application> | null = null;
  const calls = mockApi({
    ...base, "GET /jobs": () => jobPage([job({ application_status: entry?.status ?? null })]), "GET /applications": () => ({ items: entry ? [entry] : [], total: 1, next_cursor: null }),
    "POST /applications": (body) => (entry = application(body)), "PATCH /applications/:id": (body) => (entry = { ...entry!, ...body }), "DELETE /applications/:id": () => { entry = null; },
  });
  renderApp(<App />, "/jobs");
  const tick = await screen.findByRole("checkbox", { name: "Applied to Backend Developer" });
  expect(tick).not.toBeChecked();
  await userEvent.click(tick);
  await waitFor(() => expect(tick).toBeEnabled());
  expect(tick).toBeChecked();
  expect(calls.find((c) => c.key === "POST /applications")?.body).toEqual({ job_id: 7, status: "applied", applied_on: expect.stringMatching(/^\d{4}-\d\d-\d\d$/) });
  await userEvent.click(tick);
  await waitFor(() => expect(tick).toBeEnabled());
  expect(tick).not.toBeChecked();
  expect(entry).toBeNull();
  await userEvent.click(tick);
  await waitFor(() => expect(tick).toBeEnabled());
  entry = { ...entry!, notes: "Call Asha" };
  await userEvent.click(tick);
  await waitFor(() => expect(tick).toBeEnabled());
  expect(entry).toMatchObject({ status: "interested", applied_on: null, notes: "Call Asha" }); // notes are never deleted
});

test("a job past the applied stage stays ticked", () => {
  mockApi(base);
  renderApp(<JobCard job={job({ application_status: "interview" })} />);
  const tick = screen.getByRole("checkbox", { name: "Applied to Backend Developer" });
  expect(tick).toBeChecked();
  expect(tick).toBeDisabled();
});

test("job details keep the posting and the analysis apart, and never run its markup", async () => {
  const detail: JobDetail = { ...job(), description: "About us\n• Build APIs\n<img src=x onerror=alert(1)>", company_url: null, category: null, education: null, required_skills: ["Python"], preferred_skills: [], mentioned_skills: [] };
  const calls = mockApi({ ...base, "GET /jobs/:id": () => detail, "POST /applications": () => application() });
  const { container } = renderApp(<App />, "/jobs/7?profile=3");
  const analysis = await screen.findByRole("region", { name: "How it fits you" });
  expect(analysis).toHaveTextContent("Rule-based analysis, without AI. Not part of the original posting.");
  expect(within(analysis).getByText("Unknown")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "From the original posting" })).toHaveTextContent("<img src=x onerror=alert(1)>");
  expect(container.querySelector('img[src="x"]')).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText("Application status"), "applied");
  await waitFor(() => expect(calls.find((c) => c.key === "POST /applications")?.body).toMatchObject({ job_id: 7, status: "applied", applied_on: expect.stringMatching(/^\d{4}-\d\d-\d\d$/) }));
});

test("applications can be filtered, updated and removed", async () => {
  const calls = mockApi({ ...base, "GET /applications": () => ({ items: [application()], total: 1, next_cursor: null }), "PATCH /applications/:id": (body) => application(body), "DELETE /applications/:id": () => undefined });
  renderApp(<App />, "/applications");
  await userEvent.selectOptions(await screen.findByLabelText("Status of Backend Developer"), "interview");
  await waitFor(() => expect(calls.find((c) => c.key === "PATCH /applications/:id")?.body).toEqual({ status: "interview" }));
  await userEvent.type(screen.getByLabelText("Notes"), "Call Asha");
  await userEvent.click(screen.getByRole("button", { name: "Save notes" }));
  await waitFor(() => expect(calls.filter((c) => c.key === "PATCH /applications/:id").at(-1)?.body).toEqual({ notes: "Call Asha" }));
  await userEvent.selectOptions(screen.getByLabelText("Filter by status"), "offer");
  await waitFor(() => expect(calls.at(-1)?.url.searchParams.get("status")).toBe("offer"));
  await userEvent.click(await screen.findByRole("button", { name: "Remove" }));
  expect(calls.some((c) => c.key.startsWith("DELETE"))).toBe(false); // asks first
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(calls.some((c) => c.key === "DELETE /applications/:id")).toBe(true));
});

test("jobs are continued with a cursor, without page numbers", async () => {
  let down = true;
  const calls = mockApi({
    ...base, "GET /jobs": (_, url) => {
      if (!url.searchParams.has("cursor")) return { ...jobPage([job(), job({ id: 8, title: "Data Engineer" })]), total: 3, next_cursor: "after-8" };
      return down ? failure(502, "") : jobPage([job({ id: 8, title: "Data Engineer" }), job({ id: 9, title: "QA Engineer" })]); // 8 moved while the list was open
    },
  });
  renderApp(<App />, "/jobs");
  await userEvent.click(await screen.findByRole("button", { name: "Show more" }));
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(screen.getAllByRole("article")).toHaveLength(2); // what was loaded stays
  down = false;
  await userEvent.click(screen.getByRole("button", { name: "Show more" }));
  expect(await screen.findByRole("heading", { name: "QA Engineer" })).toBeInTheDocument();
  expect(screen.getAllByRole("article")).toHaveLength(3);
  expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  expect(screen.queryByRole("navigation", { name: "Pages" })).not.toBeInTheDocument();
  const last = calls.filter((c) => c.key === "GET /jobs").at(-1)!.url.searchParams;
  expect([last.get("cursor"), last.get("min_score"), last.has("page")]).toEqual(["after-8", "60", false]);
});

test("applications and notifications continue with a cursor too", async () => {
  const note = (id: number) => ({ id, type: "new_match", title: `Match ${id}`, body: "", job_id: null, session_id: null, read_at: null, created_at: "2026-12-21T00:00:00Z" });
  mockApi({
    ...base,
    "GET /applications": (_, url) => (url.searchParams.get("cursor") === "a" ? { items: [application({ id: 3, job: job({ title: "QA Engineer" }) })], total: 2, next_cursor: null } : { items: [application()], total: 2, next_cursor: "a" }),
    "GET /notifications": (_, url) => (url.searchParams.get("cursor") === "n" ? { items: [note(1)], total: 2, unread: 2, next_cursor: null } : { items: [note(2)], total: 2, unread: 2, next_cursor: "n" }),
  });
  renderApp(<App />, "/applications");
  await userEvent.click(await screen.findByRole("button", { name: "Show more" }));
  expect(await screen.findByRole("heading", { name: "QA Engineer" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Notifications, 2 unread" }));
  await userEvent.click(screen.getByRole("button", { name: "Show more" }));
  expect(await screen.findByText("Match 1")).toBeInTheDocument();
  expect(screen.getByText("Match 2")).toBeInTheDocument();
});

test("a failed load can be retried", async () => {
  let down = true;
  mockApi({ ...base, "GET /jobs": () => (down ? Response.json(null, { status: 502 }) : jobPage([job()])) });
  renderApp(<App />, "/jobs");
  expect(await screen.findByRole("alert")).toHaveTextContent("The server isn’t responding properly");
  down = false;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("heading", { name: "Backend Developer" })).toBeInTheDocument();
});

test("formatting", () => {
  expect(salary({ salary_min: 40, salary_max: null, salary_currency: "USD", salary_period: "hour" })).toBe("From $40 per hour");
  expect(salary({ salary_min: 1, salary_max: 2, salary_currency: null, salary_period: null })).toBeNull();
  expect(experience({ experience_min: 0, experience_max: 0 })).toBe("No experience needed");
  expect(experience({ experience_min: 5, experience_max: null })).toBe("5+ years");
  expect(ago("2026-12-21T00:00:00Z", Date.parse("2026-12-22T00:00:00Z"))).toBe("1 day ago");
  expect(safeUrl("data:text/html,x")).toBeUndefined();
});
