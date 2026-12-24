import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { criteria, failure, job, jobPage, mockApi, renderApp, search, user } from "./helpers";

beforeEach(() => { vi.stubGlobal("EventSource", undefined); window.scrollTo = vi.fn(); });
afterEach(() => vi.unstubAllGlobals());

const base = { "GET /auth/me": () => user, "GET /notifications": () => ({ items: [], total: 0, unread: 0, next_cursor: null }), "GET /sources": () => [] };
const crawled = (overrides = {}) => search({
  id: 9, trigger: "page", status: "completed", criteria: { ...criteria, page_url: "https://www.acme.example/careers" }, jobs_found: 1, jobs_relevant: 1,
  sources: [{ source_key: "career_pages", name: "Company career pages", status: "succeeded", listings_scanned: 1, jobs_kept: 1, jobs_new: 1, message: null, started_at: null, finished_at: null }], ...overrides,
});

test("a pasted link is crawled, and all its jobs are listed", async () => {
  let pages: ReturnType<typeof search>[] = [];
  const calls = mockApi({
    ...base, "GET /search": (_, url) => (url.searchParams.get("kind") === "page" ? pages : [search()]), "GET /search/:id": () => crawled(),
    "POST /search/page": () => { pages = [crawled()]; return crawled(); }, "GET /search/:id/results": () => jobPage([job({ title: "Site Engineer" })]),
  });
  renderApp(<App />, "/crawl");
  await userEvent.click(await screen.findByRole("button", { name: "Find jobs" }));
  expect(screen.getByLabelText("Careers page link")).toBeInvalid();
  expect(calls.some((c) => c.key === "POST /search/page")).toBe(false);
  await userEvent.type(screen.getByLabelText("Careers page link"), " acme.example/careers ");
  await userEvent.click(screen.getByRole("button", { name: "Find jobs" }));
  expect(await screen.findByText("1 job found, 1 relevant to you")).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: "Site Engineer" })).toBeInTheDocument();
  expect(calls.find((c) => c.key === "POST /search/page")?.body).toEqual({ url: "acme.example/careers" });
  expect(calls.find((c) => c.key === "GET /search/:id/results")?.url.searchParams.has("min_score")).toBe(false); // low matches are shown too
});

test("a refused link and a page without jobs are explained", async () => {
  const message = "No jobs were recognised on this page.";
  const empty = crawled({ status: "partial", jobs_found: 0, sources: [{ ...crawled().sources[0], status: "partial", message }] });
  mockApi({ ...base, "GET /search": (_, url) => (url.searchParams.get("kind") === "page" ? [empty] : [search()]), "GET /search/:id": () => empty, "POST /search/page": () => failure(422, "x", [{ field: "url", message: "This site does not permit automated access" }]) });
  renderApp(<App />, "/crawl");
  expect(await screen.findByText("No jobs found on this page")).toBeInTheDocument();
  expect(screen.getByText(message)).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Careers page link"), "linkedin.com/jobs");
  await userEvent.click(screen.getByRole("button", { name: "Find jobs" }));
  await waitFor(() => expect(screen.getByLabelText("Careers page link")).toBeInvalid());
  expect(screen.getByText("This site does not permit automated access")).toBeInTheDocument();
});

test("without any search yet, it asks for one first", async () => {
  mockApi({ ...base, "GET /search": () => [] });
  renderApp(<App />, "/crawl");
  expect(await screen.findByRole("link", { name: "Go to Search" })).toHaveAttribute("href", "/");
});
