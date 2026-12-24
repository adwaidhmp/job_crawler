import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ResumePanel } from "../components/ResumePanel";
import type { Resume } from "../types/api";
import { failure, mockApi, renderApp, user } from "./helpers";

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false; };
});
afterEach(() => vi.unstubAllGlobals());

const saved: Resume = { filename: "cv.pdf", size: 250_000, uploaded_at: new Date().toISOString() };
const file = (name = "cv.pdf", bytes = 10) => new File([new Uint8Array(bytes)], name);
const me = { "GET /auth/me": () => user };

test("a resume is uploaded, shown and deleted", async () => {
  const calls = mockApi({ ...me, "GET /auth/me/resume": () => null, "PUT /auth/me/resume": () => saved, "DELETE /auth/me/resume": () => undefined });
  renderApp(<ResumePanel />);
  await screen.findByRole("button", { name: "Upload resume" });
  const chosen = file("My CV.pdf");
  await userEvent.upload(screen.getByLabelText("Resume file"), chosen);
  expect(await screen.findByText("Resume uploaded.")).toBeInTheDocument();
  const sent = calls.find((c) => c.key === "PUT /auth/me/resume")!;
  expect(sent.url.searchParams.get("filename")).toBe("My CV.pdf");
  expect(sent.body).toBe(chosen);
  expect(screen.getByText("244 KB, uploaded just now")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Download" })).toHaveAttribute("href", "/api/auth/me/resume/file");
  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  expect(calls.some((c) => c.key === "DELETE /auth/me/resume")).toBe(false); // asks first
  await userEvent.click(screen.getAllByRole("button", { name: "Delete", hidden: true }).at(-1)!);
  expect(await screen.findByRole("button", { name: "Upload resume" })).toBeInTheDocument();
});

test("wrong files are not sent, and a dropped file is", async () => {
  const calls = mockApi({ ...me, "GET /auth/me/resume": () => null, "PUT /auth/me/resume": () => failure(422, "Not a real PDF.") });
  renderApp(<ResumePanel />);
  const area = (await screen.findByText("or drag the file here")).parentElement!.parentElement!;
  fireEvent.drop(area, { dataTransfer: { files: [file("photo.png")] } });
  expect(await screen.findByRole("alert")).toHaveTextContent("PDF or Word");
  fireEvent.drop(area, { dataTransfer: { files: [file("cv.pdf", 5 * 1024 * 1024 + 1)] } });
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("larger than 5 MB"));
  expect(calls.some((c) => c.key === "PUT /auth/me/resume")).toBe(false);
  fireEvent.drop(area, { dataTransfer: { files: [file()] } });
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Not a real PDF."));
});
