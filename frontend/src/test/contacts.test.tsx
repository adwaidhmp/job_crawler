import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { ContactPanel } from "../components/Contacts";
import { JobCard } from "../components/JobCard";
import type { Contacts } from "../types/api";
import { job, mockApi, renderApp, user } from "./helpers";

afterEach(() => vi.unstubAllGlobals());
const contacts = (overrides: Partial<Contacts> = {}): Contacts => ({
  status: "done", website: "https://acme.example/", website_guessed: true, checked_at: null, items: [
    { kind: "email", value: "hr@acme.example", hr: true, page: "https://www.acme.example/careers" }, { kind: "email", value: "info@acme.example", hr: false, page: null },
    { kind: "phone", value: "+91 484 400 5678", hr: false, page: "https://acme.example/contact" }], ...overrides,
});

test("a card shows the best contacts, and the page shows all of them with their origin", async () => {
  mockApi({ "GET /auth/me": () => user });
  const { unmount } = renderApp(<JobCard job={job({ contacts: contacts() })} />);
  expect(screen.getByRole("link", { name: "Email hr@acme.example" })).toHaveAttribute("href", "mailto:hr@acme.example");
  expect(screen.getByRole("link", { name: /Phone/ })).toHaveAttribute("href", "tel:+914844005678");
  expect(screen.queryByText("info@acme.example")).not.toBeInTheDocument();
  unmount();
  renderApp(<ContactPanel job={job({ contacts: contacts() })} />);
  expect(screen.getAllByRole("listitem")).toHaveLength(3);
  expect(within(screen.getAllByRole("listitem")[1]!).getByText("from the job posting")).toBeInTheDocument();
  expect(screen.getByText(/Check that it is the right company/)).toBeInTheDocument();
});

test("contacts can be looked up on request, and an empty answer is said plainly", async () => {
  const calls = mockApi({ "GET /auth/me": () => user, "POST /jobs/:id/contacts": () => contacts({ status: "searching", items: [] }) });
  const { unmount } = renderApp(<JobCard job={job()} />);
  await userEvent.click(screen.getByRole("button", { name: /Find HR contact/ }));
  expect(calls.some((c) => c.key === "POST /jobs/:id/contacts" && c.url.pathname === "/api/jobs/7/contacts")).toBe(true);
  unmount();
  const second = renderApp(<JobCard job={job({ contacts: contacts({ status: "searching", items: [] }) })} />);
  expect(screen.getByText(/Looking for HR contacts/)).toBeInTheDocument();
  second.unmount();
  renderApp(<JobCard job={job({ contacts: contacts({ items: [] }) })} />);
  expect(screen.getByText("No HR contact published")).toBeInTheDocument();
});
