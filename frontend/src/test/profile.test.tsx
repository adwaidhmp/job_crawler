import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { SearchForm } from "../components/SearchForm";
import { failure, mockApi, profile, renderApp, search, user } from "./helpers";

beforeEach(() => { window.scrollTo = vi.fn(); vi.stubGlobal("EventSource", class extends EventTarget { close() {} }); });
afterEach(() => vi.unstubAllGlobals());

const base = {
  "GET /auth/me": () => user, "GET /notifications": () => ({ items: [], total: 0, unread: 0, next_cursor: null }), "GET /skills": () => [], "GET /auth/me/resume": () => null, "GET /sources": () => [],
  "GET /search": () => [], "GET /search/:id/results": () => ({ items: [], total: 0, next_cursor: null, companies: [] }),
};

test("the profile is edited, saved, and starts a search", async () => {
  const calls = mockApi({ ...base, "GET /auth/me/profile": () => profile(), "PUT /auth/me/profile": (body) => body, "POST /search/start": () => search(), "GET /search/:id": () => search() });
  renderApp(<App />, "/profile");
  const save = await screen.findByRole("button", { name: "Save profile" });
  expect(save).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Find jobs for me" })).not.toBeInTheDocument();
  await userEvent.clear(screen.getByLabelText("Name"));
  await userEvent.type(screen.getByLabelText("Name"), "Sam Roy");
  await userEvent.type(screen.getByLabelText("Job role"), "Python Developer");
  await userEvent.selectOptions(screen.getByLabelText("Years of experience"), "0-1");
  await userEvent.type(screen.getByLabelText("Preferred locations"), "Kerala{Enter}");
  await userEvent.click(save);
  expect(await screen.findByText("Profile saved.")).toBeInTheDocument();
  expect(within(screen.getAllByRole("link", { name: /My profile/ })[0]!).getByText("Sam Roy")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Find jobs for me" }));
  await waitFor(() => expect(calls.find((c) => c.key === "POST /search/start")?.body.criteria).toMatchObject({ role: "Python Developer", experience: "0-1", locations: ["Kerala"] }));
});

test("a rejected value is shown at its field", async () => {
  mockApi({ ...base, "GET /auth/me/profile": () => profile(), "PUT /auth/me/profile": () => failure(422, "Enter a phone number", [{ field: "phone", message: "Enter a phone number" }]) });
  renderApp(<App />, "/profile");
  await userEvent.type(await screen.findByLabelText(/^Phone/), "abc");
  await userEvent.click(screen.getByRole("button", { name: "Save profile" }));
  await waitFor(() => expect(screen.getByLabelText(/^Phone/)).toBeInvalid());
});

test("the password form checks its fields and shows a wrong current password", async () => {
  const calls = mockApi({ ...base, "GET /auth/me/profile": () => profile(), "POST /auth/me/password": () => failure(400, "Your current password is incorrect.") });
  renderApp(<App />, "/profile");
  await userEvent.type(await screen.findByLabelText("Current password"), "old");
  await userEvent.type(screen.getByLabelText("New password"), "a-long-password");
  await userEvent.type(screen.getByLabelText("New password again"), "a-long-passwore");
  await userEvent.click(screen.getByRole("button", { name: "Change password" }));
  expect(screen.getByLabelText("New password again")).toBeInvalid();
  expect(calls.some((c) => c.key === "POST /auth/me/password")).toBe(false);
  await userEvent.type(screen.getByLabelText("New password again"), "{Backspace}d");
  await userEvent.click(screen.getByRole("button", { name: "Change password" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Your current password is incorrect.");
  expect(screen.getByRole("heading", { name: "My profile" })).toBeInTheDocument(); // still signed in
});

test("a search is filled in from the profile, and keeps what the profile leaves open", async () => {
  mockApi({ ...base, "GET /auth/me/profile": () => profile({ role: "AI Developer", skills: ["Python"] }) });
  const onSubmit = vi.fn();
  renderApp(<SearchForm onSubmit={onSubmit} />);
  await userEvent.click(await screen.findByRole("button", { name: "Fill from my profile" }));
  await userEvent.click(screen.getByRole("button", { name: "Start job discovery" }));
  expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ role: "AI Developer", skills: ["Python"], experience: "0-1", locations: ["India"] }));
});

test("skills used before are added to an empty profile in one click", async () => {
  const calls = mockApi({ ...base, "GET /search": () => [search()], "GET /auth/me/profile": () => profile(), "PUT /auth/me/profile": (body) => body });
  renderApp(<App />, "/profile");
  await userEvent.click(await screen.findByRole("button", { name: "Add the 1 skill from your last search" }));
  expect(screen.queryByRole("button", { name: /from your last search/ })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Save profile" }));
  await waitFor(() => expect(calls.find((c) => c.key === "PUT /auth/me/profile")?.body.skills).toEqual(["Python"]));
});

test("searching again uses the profile's skills, and the search's own while the profile has none", async () => {
  let skills = ["Django"];
  const calls = mockApi({ ...base, "GET /auth/me/profile": () => profile({ skills }), "GET /search/:id": () => search(), "POST /search/start": () => search() });
  const sent = () => calls.filter((c) => c.key === "POST /search/start").map((c) => c.body.criteria.skills);
  const { unmount } = renderApp(<App />, "/searches/5");
  await userEvent.click(await screen.findByRole("button", { name: "Search again" }));
  await waitFor(() => expect(sent()).toEqual([["Django"]]));
  unmount();
  skills = [];
  renderApp(<App />, "/searches/5");
  await userEvent.click(await screen.findByRole("button", { name: "Edit search" }));
  expect(await screen.findByText(/the 1 skill this search already has/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Start job discovery" }));
  await waitFor(() => expect(sent()).toEqual([["Django"], ["Python"]]));
});
