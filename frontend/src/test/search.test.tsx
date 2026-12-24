import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { useState } from "react";
import { SearchForm } from "../components/SearchForm";
import { SkillPicker } from "../components/SkillPicker";
import { failure, job, jobPage, mockApi, profile, renderApp, search, user } from "./helpers";

class FakeEvents extends EventTarget {
  static last: FakeEvents;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  close = vi.fn();
  constructor(readonly url: string) { super(); FakeEvents.last = this; }
  send(type: string, data: unknown) { act(() => { this.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(data) })); }); }
}
beforeEach(() => { vi.stubGlobal("EventSource", FakeEvents); window.scrollTo = vi.fn(); });
afterEach(() => vi.unstubAllGlobals());

const skills = [
  { name: "AI and machine learning", skills: [{ name: "AI", aliases: ["artificial intelligence"] }, { name: "Machine Learning", aliases: ["ml"] }] },
  { name: "Backend", skills: [{ name: "Python", aliases: [] }, { name: "FastAPI", aliases: ["fast api"] }, { name: "Django", aliases: [] }, { name: "Docker", aliases: [] }] },
];
const base = { "GET /auth/me": () => user, "GET /notifications": () => ({ items: [], total: 0, unread: 0, next_cursor: null }), "GET /sources": () => [], "GET /skills": () => skills, "GET /auth/me/profile": () => profile() };

test("the form asks for a role before it searches", async () => {
  mockApi(base);
  const onSubmit = vi.fn();
  renderApp(<SearchForm onSubmit={onSubmit} />);
  await waitFor(() => expect(screen.getByRole("button", { name: "Start job discovery" })).toBeEnabled());
  await userEvent.click(screen.getByRole("button", { name: "Start job discovery" }));
  expect(screen.getByLabelText("Job role")).toBeInvalid();
  expect(onSubmit).not.toHaveBeenCalled();
});

test("the form sends what was entered, including text not yet turned into a tag", async () => {
  mockApi({ ...base, "GET /auth/me/profile": () => profile({ skills: ["Python", "Docker"] }) });
  const onSubmit = vi.fn();
  renderApp(<SearchForm onSubmit={onSubmit} />);
  await userEvent.type(screen.getByLabelText("Job role"), " Python Backend Developer ");
  await userEvent.selectOptions(screen.getByLabelText("Years of experience"), "1-2");
  expect(screen.queryByRole("combobox", { name: /^Skills/ })).not.toBeInTheDocument(); // chosen in the profile only
  expect(screen.getByText(/the 2 skills in your profile/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Remove India" }));
  await userEvent.type(screen.getByLabelText(/^Preferred locations/), "Kerala");
  await userEvent.click(screen.getByRole("button", { name: /More options/ }));
  await userEvent.click(screen.getByLabelText("Hybrid"));
  await userEvent.type(screen.getByLabelText(/Expected salary/), "600000");
  await userEvent.click(screen.getByRole("button", { name: "Start job discovery" }));
  expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ role: "Python Backend Developer", experience: "1-2", skills: ["Python", "Docker"], locations: ["Kerala"], work_modes: ["hybrid"], expected_salary: 600000 }));
});

test("skills are ticked in a dropdown, and several typed at once are told apart", async () => {
  mockApi(base);
  const chosen = vi.fn();
  function Picker() {
    const [value, setValue] = useState(["PYTHON FAST API AI ML"]);
    return <><label htmlFor="s">Skills</label><SkillPicker id="s" value={value} onChange={(v) => { chosen(v); setValue(v); }} /><button type="button">Elsewhere</button></>;
  }
  renderApp(<Picker />);
  expect(await screen.findByRole("button", { name: "Remove Machine Learning" })).toBeInTheDocument(); // an older search, split when the list arrives
  const box = screen.getByRole("combobox", { name: /^Skills/ });
  await userEvent.click(box);
  const options = screen.getByRole("listbox", { name: "Skills" });
  expect(within(options).getAllByRole("option", { selected: true }).map((o) => o.textContent)).toEqual(["AI", "Machine Learning", "Python", "FastAPI"]);
  await userEvent.click(within(options).getByRole("option", { name: "AI" }));
  await userEvent.click(within(options).getByRole("option", { name: "Django" })); // the list stays open
  await userEvent.type(box, "doc{Enter}python{Enter}Odoo{Enter}dj");
  expect(within(options).getAllByRole("option")[0]).toHaveTextContent("Django");
  await userEvent.click(screen.getByRole("button", { name: "Elsewhere" })); // "dj" was only a search
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  expect(chosen).toHaveBeenLastCalledWith(["Python", "FastAPI", "Machine Learning", "Django", "Docker", "Odoo"]);
});

test("a first search runs live and shows real source results", async () => {
  let current = search({ status: "queued", sources: [], jobs_found: 0, jobs_relevant: 0, finished_at: null });
  let found: ReturnType<typeof job>[] = [];
  const calls = mockApi({ ...base, "GET /search": () => [], "POST /search/start": () => current, "GET /search/:id": () => current, "GET /search/:id/results": () => jobPage(found) });
  renderApp(<App />);
  await userEvent.type(await screen.findByLabelText("Job role"), "Python Backend Developer");
  await userEvent.click(screen.getByRole("button", { name: "Start job discovery" }));
  expect(await screen.findByText("Waiting for a worker to start this search")).toBeInTheDocument();
  expect(calls.find((c) => c.key === "POST /search/start")?.body.criteria.role).toBe("Python Backend Developer");
  expect(FakeEvents.last.url).toBe("/api/search/5/progress");

  const running = search({ status: "crawling", sources: search().sources.map((s, i) => ({ ...s, status: i === 0 ? "running" : s.status })), sources_succeeded: 0, finished_at: null });
  FakeEvents.last.send("progress", running);
  expect(await screen.findByText("Searching sources: 1 of 2 finished")).toBeInTheDocument();
  expect(screen.getByText("remotive.com could not be reached")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Search again" })).toBeDisabled();

  current = search();
  found = [job()];
  FakeEvents.last.send("progress", current);
  expect(await screen.findByText("Search finished, but 1 source did not answer completely")).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: "Backend Developer" }, { timeout: 4000 })).toBeInTheDocument();
  const totals = screen.getByLabelText("Results");
  expect(within(totals).getByText("Jobs discovered").nextSibling).toHaveTextContent("40");
  expect(within(totals).getByText("Sources failed").nextSibling).toHaveTextContent("1");
});

test("a rejected search explains the problem at the field", async () => {
  mockApi({ ...base, "GET /search": () => [], "POST /search/start": () => failure(422, "Too many places", [{ field: "criteria.locations", message: "Too many places" }]) });
  renderApp(<App />);
  await userEvent.type(await screen.findByLabelText("Job role"), "Nurse");
  await userEvent.click(screen.getByRole("button", { name: "Start job discovery" }));
  await waitFor(() => expect(screen.getByLabelText(/^Preferred locations/)).toBeInvalid());
  expect(screen.getByRole("alert")).toHaveTextContent("Too many places");
});

test("signing in opens the app, and a wrong password does not", async () => {
  let ok = false;
  mockApi({ ...base, "GET /auth/me": () => failure(401, "Please sign in."), "GET /search": () => [], "GET /auth/options": () => ({ registration_open: false }), "POST /auth/login": () => (ok ? { user } : failure(401, "The username or password is incorrect.")) });
  renderApp(<App />);
  await userEvent.type(await screen.findByLabelText("Username or email"), "sam");
  await userEvent.type(screen.getByLabelText("Password"), "secret-password");
  expect(screen.queryByRole("button", { name: "Create an account" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("incorrect");
  ok = true;
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("heading", { name: "Find jobs that fit you" })).toBeInTheDocument();
});
