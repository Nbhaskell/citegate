import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import type {
  KeyOut,
  LoadTest,
  Overview,
  RequestPage,
  RequestRow,
  RouteOut,
  Status,
} from "./api/client";

const status: Status = {
  service: "citegate",
  version: "0.1.0",
  allow_hosted: false,
  synthetic_data: true,
  providers: null,
  database: "ok",
  tracing: "off",
  spend_usd_today: "0",
};

const row: RequestRow = {
  id: 41,
  request_id: "req_demo_0001",
  key: "demo-app",
  route: "citetune-q4-half-flag4:4b",
  model_answered: "fake",
  status: 200,
  input_tokens: 300,
  output_tokens: 40,
  cost_microusd: 120,
  latency_ms: 25,
  cache_hit: false,
  attempts: [
    { provider: "ollama", model: "citetune-q4-half-flag4:4b", outcome: "timeout" },
    { provider: "fake", model: "fake", outcome: "ok" },
  ],
  created_at: "2026-12-15T10:00:00Z",
};

const overview: Overview = {
  hours: 24,
  requests: 10,
  errors: 1,
  cost_microusd: 2520,
  cache_hits: 2,
  fallbacks: 1,
  p50_latency_ms: 30,
  p95_latency_ms: 2400,
  by_model: [{ name: "fake", requests: 10, errors: 1, cost_microusd: 2520, p95_latency_ms: 30 }],
  by_key: [{ name: "demo-app", requests: 10, errors: 1, cost_microusd: 2520, p95_latency_ms: 30 }],
  series: [
    { start: "2026-12-15T09:00:00Z", requests: 4, errors: 0, cost_microusd: 480 },
    { start: "2026-12-15T10:00:00Z", requests: 6, errors: 1, cost_microusd: 2040 },
  ],
};

const key: KeyOut = {
  name: "demo-app",
  rate_per_minute: 120,
  daily_limit_microusd: 100_000,
  created_at: "2026-12-14T10:00:00Z",
  revoked_at: null,
  requests_24h: 12,
  cost_today_microusd: 360,
};

const rule: RouteOut = {
  name: "fake",
  steps: [{ provider: "fake", model: "fake", timeout_s: 30 }],
  cache_ttl_s: 3600,
  is_default: true,
};

const loadTest: LoadTest = {
  id: 1,
  name: "fake-cache-hit",
  target: "local",
  run_at: "2026-12-13T10:00:00Z",
  duration_s: 60,
  requests: 3000,
  error_rate: 0,
  p50_ms: 2.3,
  p95_ms: 4.6,
  p99_ms: 8,
  overhead_p50_ms: 1.6,
  synthetic: true,
};

function json(body: unknown, code = 200): Response {
  return new Response(JSON.stringify(body), {
    status: code,
    headers: { "Content-Type": "application/json" },
  });
}

function failure(code: string, message: string, httpStatus = 500): Response {
  return json({ error: { code, message, request_id: "req_x" } }, httpStatus);
}

type Handler = (url: string, init?: RequestInit) => Promise<Response> | Response;

/** A fake API: logged in, with the given answers by path; anything else answers 404. */
function fakeApi(answers: Record<string, Handler>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const path = url.split("?")[0];
    if (path === "/api/status") return json(status);
    if (path === "/api/admin/session" && !answers[path]) return json({ logged_in: true });
    const handler = answers[path];
    return handler ? handler(url, init) : failure("not_found", "Not found.", 404);
  });
  vi.stubGlobal("fetch", fetch);
  return calls;
}

const never = () => new Promise<Response>(() => {});

function at(hash: string) {
  window.location.hash = hash;
  render(<App />);
}

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("login", () => {
  it("shows the login when there is no session, and the API's message for a wrong password", async () => {
    let loggedIn = false;
    fakeApi({
      "/api/admin/session": () =>
        loggedIn ? json({ logged_in: true }) : failure("not_logged_in", "Log in first.", 401),
      "/api/admin/login": (_url, init) => {
        const body = JSON.parse(String(init?.body)) as { password: string };
        if (body.password !== "right") return failure("login_failed", "The password is wrong.", 401);
        loggedIn = true;
        return json({ logged_in: true });
      },
      "/api/admin/overview": () => json(overview),
    });
    at("#/");
    const password = await screen.findByLabelText("Admin password");
    expect(screen.getByText(/Demo data\. Every key, prompt/)).toBeInTheDocument();
    fireEvent.change(password, { target: { value: "wrong" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The password is wrong.");
    fireEvent.change(password, { target: { value: "right" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
  });

  it("goes back to the login when the session ends", async () => {
    fakeApi({ "/api/admin/overview": () => failure("not_logged_in", "Log in first.", 401) });
    at("#/");
    expect(await screen.findByText("Your session ended. Log in again.")).toBeInTheDocument();
  });
});

describe("shell", () => {
  it("shows the demo-data label and the hosted notice", async () => {
    fakeApi({ "/api/admin/overview": never });
    vi.mocked(fetch).mockImplementation(async (url) => {
      const path = String(url).split("?")[0];
      if (path === "/api/status") return json({ ...status, allow_hosted: true });
      if (path === "/api/admin/session") return json({ logged_in: true });
      return never();
    });
    at("#/");
    expect(await screen.findByText(/Hosted models on/)).toBeInTheDocument();
    expect(screen.getByText("Demo data", { selector: ".chip" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
  });

  it("shows a not-found page for an unknown address", async () => {
    fakeApi({});
    at("#/nothing");
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });
});

// Each screen: loading, empty, error with a working "Try again", and data.
const SCREENS: {
  name: string;
  hash: string;
  path: string;
  what: string;
  empty: unknown;
  emptyText: string | RegExp;
  data: unknown;
  dataText: string;
}[] = [
  {
    name: "Overview",
    hash: "#/",
    path: "/api/admin/overview",
    what: "overview",
    empty: { ...overview, requests: 0, by_model: [], by_key: [], series: [] },
    emptyText: "No requests in this time range",
    data: overview,
    dataText: "30 ms / 2.4 s",
  },
  {
    name: "Requests",
    hash: "#/requests",
    path: "/api/admin/requests",
    what: "requests",
    empty: { rows: [], next_before: null } satisfies RequestPage,
    emptyText: "No requests",
    data: { rows: [row], next_before: null } satisfies RequestPage,
    dataText: "demo-app",
  },
  {
    name: "Keys",
    hash: "#/keys",
    path: "/api/admin/keys",
    what: "keys",
    empty: [],
    emptyText: "No keys yet",
    data: [key],
    dataText: "120 / min",
  },
  {
    name: "Routes",
    hash: "#/routes",
    path: "/api/admin/routes",
    what: "routes",
    empty: [],
    emptyText: "No rules",
    data: [rule],
    dataText: "fake · fake (30 s)",
  },
  {
    name: "Load tests",
    hash: "#/loadtests",
    path: "/api/admin/loadtests",
    what: "load tests",
    empty: [],
    emptyText: "No load tests yet",
    data: [loadTest],
    dataText: "fake-cache-hit",
  },
];

describe.each(SCREENS)("$name screen", (s) => {
  it("shows loading", async () => {
    fakeApi({ [s.path]: never });
    at(s.hash);
    expect(await screen.findByText(`Loading the ${s.what}…`)).toBeInTheDocument();
  });

  it("shows the empty state", async () => {
    fakeApi({ [s.path]: () => json(s.empty) });
    at(s.hash);
    expect(await screen.findByText(s.emptyText)).toBeInTheDocument();
  });

  it("shows the error with the request id, and loads again on Try again", async () => {
    let fail = true;
    fakeApi({
      [s.path]: () => (fail ? failure("database_unavailable", "The database cannot be reached.", 503) : json(s.data)),
    });
    at(s.hash);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(`The ${s.what} could not be loaded`);
    expect(alert).toHaveTextContent("The database cannot be reached. (request req_x)");
    fail = false;
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(s.dataText)).toBeInTheDocument();
  });

  it("shows the data", async () => {
    fakeApi({ [s.path]: () => json(s.data) });
    at(s.hash);
    expect(await screen.findByText(s.dataText)).toBeInTheDocument();
    expect(document.title).toBe(`${s.name} – CiteGate`);
  });
});

describe("screens", () => {
  it("overview asks again for another time range and has a table view of the chart", async () => {
    const calls = fakeApi({
      "/api/admin/overview": (url) => json({ ...overview, hours: Number(url.split("hours=")[1]) }),
    });
    at("#/");
    await screen.findByText("30 ms / 2.4 s");
    expect(screen.getByRole("img", { name: /Requests per hour: highest 6/ })).toBeInTheDocument();
    expect(screen.getByText("Show as a table")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Time range"), { target: { value: "168" } });
    await screen.findByRole("img", { name: /Requests per day/ });
    expect(calls.some((c) => c.url.endsWith("hours=168"))).toBe(true);
  });

  it("requests filter for errors and page back", async () => {
    const calls = fakeApi({
      "/api/admin/requests": (url) =>
        json({ rows: [row], next_before: url.includes("before") ? null : 41 } satisfies RequestPage),
    });
    at("#/requests");
    await screen.findByText("demo-app");
    fireEvent.click(screen.getByRole("button", { name: "Older" }));
    await screen.findByRole("button", { name: "Newer" });
    expect(calls.some((c) => c.url.includes("before=41"))).toBe(true);
    fireEvent.change(screen.getByLabelText("Show"), { target: { value: "error" } });
    await screen.findByText("demo-app");
    expect(calls.some((c) => c.url.includes("outcome=error"))).toBe(true);
  });

  it("request detail lists each step with its outcome", async () => {
    fakeApi({ "/api/admin/requests/41": () => json(row) });
    at("#/requests/41");
    expect(await screen.findByRole("heading", { name: "Request 41" })).toBeInTheDocument();
    expect(screen.getByText("Timed out")).toBeInTheDocument();
    expect(screen.getByText("Answered")).toBeInTheDocument();
    expect(screen.getByText("$0.00012")).toBeInTheDocument();
  });

  it("a new key is shown once, then the list loads again", async () => {
    let created = false;
    const calls = fakeApi({
      "/api/admin/keys": (_url, init) => {
        if (init?.method === "POST") {
          created = true;
          return json({ name: "new-app", key: "cg_secret_value" }, 201);
        }
        return json(created ? [key, { ...key, name: "new-app" }] : [key]);
      },
    });
    at("#/keys");
    await screen.findByText("120 / min");
    fireEvent.click(screen.getByRole("button", { name: "New key" }));
    const create = screen.getByRole("button", { name: "Create key" });
    expect(create).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "new-app" } });
    fireEvent.click(create);
    expect(await screen.findByText("cg_secret_value")).toBeInTheDocument();
    const post = calls.find((c) => c.init?.method === "POST");
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      name: "new-app",
      rate_per_minute: 60,
      daily_limit_usd: "0.10",
    });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(await screen.findByRole("rowheader", { name: "new-app" })).toBeInTheDocument();
    expect(screen.queryByText("cg_secret_value")).not.toBeInTheDocument();
  });

  it("a rule edit sends the steps in order", async () => {
    const calls = fakeApi({
      "/api/admin/routes": () => json([rule]),
      "/api/admin/routes/fake": (_url, init) =>
        json({ name: "fake", ...(JSON.parse(String(init?.body)) as object) }),
    });
    at("#/routes");
    await screen.findByText("fake · fake (30 s)");
    fireEvent.click(screen.getByRole("button", { name: "Edit fake" }));
    fireEvent.click(screen.getByRole("button", { name: "Add a step" }));
    fireEvent.change(screen.getByLabelText("Model 2"), { target: { value: "other" } });
    fireEvent.click(screen.getByRole("button", { name: "Save rule" }));
    expect(await screen.findByText("Rule saved. New requests use it at once.")).toBeInTheDocument();
    const put = calls.find((c) => c.init?.method === "PUT");
    expect(JSON.parse(String(put?.init?.body))).toEqual({
      steps: [
        { provider: "fake", model: "fake", timeout_s: 30 },
        { provider: "fake", model: "other", timeout_s: 30 },
      ],
      cache_ttl_s: 3600,
      is_default: true,
    });
  });
});
