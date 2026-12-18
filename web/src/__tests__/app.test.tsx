// Component tests: fetch is mocked; no network. Synthetic values only.
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ApiError, get, post, setCsrf, startSession } from "../api";
import { ClassPill, ErrorBox, Sparkline } from "../ui";
import Corrections from "../pages/Corrections";
import { CorrectionForm } from "../pages/Patient";

type Handler = (url: string, init?: RequestInit) => any;
let routes: Record<string, Handler> = {};
let calls: { url: string; init?: RequestInit }[] = [];

function json(body: any, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

beforeEach(() => {
  routes = {};
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const path = url.split("?")[0];
    const key = `${init?.method || "GET"} ${path}`;
    const h = routes[key];
    if (!h) return json({ code: "error", message: `no route ${key}` }, 404);
    const r = h(url, init);
    return r instanceof Response ? r : json(r);
  }));
  location.hash = "";
  localStorage.clear();
  sessionStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const project = { open: true, id: "p1", name: "Synthetic", reports: 3, patients: 2, profile: "Example", corrections: 0 };

describe("api", () => {
  it("sends the CSRF header from memory and never uses browser storage", async () => {
    routes["POST /api/x"] = () => ({ ok: 1 });
    setCsrf("tok123");
    await post("/api/x", { a: 1 });
    const h = calls[0].init!.headers as Record<string, string>;
    expect(h["X-CSRF-Token"]).toBe("tok123");
    expect(localStorage.length + sessionStorage.length).toBe(0);
  });

  it("turns error responses into ApiError with code and message", async () => {
    routes["GET /api/y"] = () => json({ code: "locked", message: "Cannot write results.xlsx" }, 423);
    const e = await get("/api/y").catch((x) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect(e.code).toBe("locked");
    expect(e.message).toContain("Cannot write");
  });

  it("exchanges the launch token and removes it from the address bar", async () => {
    routes["POST /api/session"] = () => ({ csrf: "c1" });
    routes["GET /api/session/state"] = () => ({ csrf: "c1", project: { open: false }, version: "1.10.0" });
    location.hash = "#launch=secret-token";
    await startSession(location.hash);
    expect(location.hash).toBe("#/projects");
    expect(String(calls[0].init!.body)).toContain("secret-token");
    expect(calls[0].url).not.toContain("secret-token");
  });
});

describe("App shell", () => {
  it("shows the no-session screen when the server refuses", async () => {
    routes["GET /api/session/state"] = () => json({ code: "session", message: "Not signed in." }, 401);
    render(<App />);
    expect(await screen.findByText(/Accio Web/i)).toBeTruthy();
    await waitFor(() => expect(document.body.textContent).toMatch(/sign|window|Open in browser/i));
  });

  it("renders navigation and switches pages on hash change", async () => {
    routes["GET /api/session/state"] = () => ({ csrf: "c", project: { open: false }, version: "1.10.0" });
    routes["GET /api/projects"] = () => ({ projects: [] });
    routes["GET /api/settings"] = () => ({ reviewer: "", dups: "Mark", policy: "exclude_confirmed", followup: true, stable_pct: 10, deid: false, review_deid: true, pseudo: false, include_text: false });
    routes["GET /api/diagnostics"] = () => ({ version: "1.10.0", python: "3.12", platform: "test", frozen: false, frontend_built: true, storage: { projects: "~/x" }, sizes_bytes: { projects: 0 }, projects: 0, jobs: {}, incomplete_transactions: 0, interrupted_jobs_at_start: 0, network: "listening on 127.0.0.1 only" });
    routes["GET /api/diagnostics/incomplete"] = () => ({ incomplete: [] });
    routes["GET /api/profiles"] = () => ({ profiles: [] });
    render(<App />);
    expect(await screen.findByRole("navigation", { name: "Main" })).toBeTruthy();
    expect(screen.getByText(/not a clinical diagnosis/i)).toBeTruthy();
    await act(async () => {
      location.hash = "#/settings";
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 }).textContent).toMatch(/Settings/));
    expect(await screen.findByText(/listening on 127.0.0.1 only/)).toBeTruthy();
  });
});

describe("ui pieces", () => {
  it("ErrorBox shows the message and the extra warning", () => {
    render(<ErrorBox error={new ApiError(409, "refused", "Not compared.", "Check the design.")} />);
    expect(screen.getByText(/Not compared/)).toBeTruthy();
    expect(screen.getByText(/Check the design/)).toBeTruthy();
  });

  it("ClassPill labels the class", () => {
    render(<ClassPill c="Likely" />);
    expect(screen.getByText("Likely")).toBeTruthy();
  });

  it("Sparkline draws one point per measurement", () => {
    const { container } = render(<Sparkline points={[["2024-01-01", 4], ["2024-06-01", 5], ["2025-01-01", 7]]} />);
    expect(container.querySelectorAll("circle").length).toBe(3);
  });
});

describe("corrections", () => {
  it("records a correction with reviewer and reason; the original is shown read-only", async () => {
    routes["POST /api/corrections"] = () => ({ id: "c1" });
    const done = vi.fn();
    const report = { report_key: "k1", classification: "Likely", measures: { "Size (mm)": 6 }, date: "2024-01-01", mrn: "D0001" };
    render(<CorrectionForm report={report} measurements={["Size (mm)"]} onDone={done} />);
    const original = screen.getByDisplayValue("Likely") as HTMLInputElement;
    expect(original.readOnly).toBe(true);
    fireEvent.change(screen.getByLabelText(/Corrected value/), { target: { value: "Unlikely" } });
    fireEvent.change(screen.getByLabelText(/Reviewer/), { target: { value: "Reviewer A" } });
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "synthetic" } });
    fireEvent.click(screen.getByRole("button", { name: "Record correction" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    const body = JSON.parse(String(calls.find((c) => c.url === "/api/corrections")!.init!.body));
    expect(body).toMatchObject({ report_key: "k1", field: "Classification", value: "Unlikely", reviewer: "Reviewer A", reason: "synthetic" });
  });

  it("shows a refused correction as an error and does not finish", async () => {
    routes["POST /api/corrections"] = () => json({ code: "input", message: "The corrected value equals the original." }, 400);
    const done = vi.fn();
    render(<CorrectionForm report={{ report_key: "k1", classification: "Likely", measures: {} }} measurements={[]} onDone={done} />);
    fireEvent.change(screen.getByLabelText(/Corrected value/), { target: { value: "Possible" } });
    fireEvent.change(screen.getByLabelText(/Reviewer/), { target: { value: "R" } });
    fireEvent.click(screen.getByRole("button", { name: "Record correction" }));
    expect(await screen.findByText(/equals the original/)).toBeTruthy();
    expect(done).not.toHaveBeenCalled();
  });

  it("corrections page shows original beside corrected and the withdrawal history", async () => {
    routes["GET /api/corrected"] = () => ({ rows: [{ report_key: "k1", source: "R-1", fields: { Classification: { original: "Likely", corrected: "Unlikely" } } }] });
    routes["GET /api/corrections"] = () => ({ corrections: [
      { id: "c1", type: "correction", field: "Classification", original: "Likely", corrected: "Unlikely", reviewer: "Reviewer A", time: "2026-12-01T10:00:00Z", reason: "x", report_id: "R-1" },
    ] });
    render(<Corrections project={{ ...project, corrections: 1 }} refresh={async () => {}} go={() => {}} />);
    expect((await screen.findAllByText("Unlikely")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Likely").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Reviewer A/).length).toBeGreaterThan(0);
    expect(screen.getByText(/never overwritten/)).toBeTruthy();
  });
});
