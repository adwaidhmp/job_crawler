import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { mockApi, renderApp, user } from "./helpers";

beforeEach(() => { window.scrollTo = vi.fn(); });
afterEach(() => vi.unstubAllGlobals());

const base = {
  "GET /auth/me": () => user, "GET /notifications": () => ({ items: [], total: 0, unread: 0, next_cursor: null }),
  "GET /config": () => ({ ai_enabled: false, ai_model: null, ai_max_jobs_per_search: 40, weights: {}, relevant_threshold: 60, high_threshold: 75 }),
};

test("settings show the address for Claude, and a connected app can be disconnected", async () => {
  let connections = [{ id: 4, name: "Claude", created_at: "2026-12-20T00:00:00Z", last_used_at: "2026-12-21T00:00:00Z" }];
  const calls = mockApi({ ...base, "GET /oauth/connections": () => ({ url: "https://jobs.example.com/mcp", connections }), "DELETE /oauth/connections/:id": () => { connections = []; } });
  renderApp(<App />, "/settings");
  expect(await screen.findByText("https://jobs.example.com/mcp")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Disconnect Claude" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Disconnect Claude" })).not.toBeInTheDocument());
  expect(calls.find((c) => c.key === "DELETE /oauth/connections/:id")?.url.pathname).toBe("/api/oauth/connections/4");
});

test("settings say what is missing while the connector is off", async () => {
  mockApi({ ...base, "GET /oauth/connections": () => ({ url: null, connections: [] }) });
  renderApp(<App />, "/settings");
  expect(await screen.findByText(/set PUBLIC_URL on the server/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Copy" })).not.toBeInTheDocument();
});
