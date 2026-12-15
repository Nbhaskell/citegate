import type { components } from "./schema";

type Schemas = components["schemas"];
export type Status = Schemas["Status"];
export type Overview = Schemas["Overview"];
export type Group = Schemas["Group"];
export type Bucket = Schemas["Bucket"];
export type RequestRow = Schemas["RequestRow"];
export type RequestPage = Schemas["RequestPage"];
export type KeyOut = Schemas["KeyOut"];
export type KeyIn = Schemas["KeyIn"];
export type KeyCreated = Schemas["KeyCreated"];
export type RouteOut = Schemas["RouteOut"];
export type RouteIn = Schemas["RouteIn"];
export type LoadTest = Schemas["LoadTest"];

/** Every refusal from the API has one shape: a code, a message for a person, a request id. */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly requestId: string | null;

  constructor(
    message: string,
    code: string,
    status = 0,
    requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.requestId = requestId;
  }
}

export const UNREACHABLE = "unreachable";
/** Sent on window when the API says the session ended, so the app can show the login. */
export const SESSION_ENDED = "citegate:session-ended";

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, { credentials: "same-origin", ...init });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError")
      throw error;
    throw new ApiError(
      "Cannot reach CiteGate. Start it with: python -m citegate",
      UNREACHABLE,
    );
  }
  if (response.ok) return response;
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    /* not JSON: fall through to the plain message */
  }
  const error = (body as { error?: Record<string, unknown> } | null)?.error;
  const code = typeof error?.code === "string" ? error.code : "http_error";
  if (response.status === 401 && code === "not_logged_in") {
    window.dispatchEvent(new Event(SESSION_ENDED));
  }
  throw new ApiError(
    typeof error?.message === "string"
      ? error.message
      : `The API answered with status ${response.status}.`,
    code,
    response.status,
    typeof error?.request_id === "string"
      ? error.request_id
      : response.headers.get("x-request-id"),
  );
}

async function json<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await (await send(path, init)).json()) as T;
}

function write<T>(method: string, path: string, body?: unknown): Promise<T> {
  return json<T>(path, {
    method,
    headers:
      body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

const ADMIN = "/api/admin";

export interface RequestQuery {
  before?: number;
  key?: string;
  outcome?: "ok" | "error";
}

export const api = {
  status: (signal?: AbortSignal) => json<Status>("/api/status", { signal }),
  session: (signal?: AbortSignal) =>
    json<{ logged_in: boolean }>(`${ADMIN}/session`, { signal }),
  login: (password: string) =>
    write<{ logged_in: boolean }>("POST", `${ADMIN}/login`, { password }),
  logout: () => send(`${ADMIN}/logout`, { method: "POST" }),
  overview: (hours: number, signal?: AbortSignal) =>
    json<Overview>(`${ADMIN}/overview?hours=${hours}`, { signal }),
  requests: (query: RequestQuery, signal?: AbortSignal) => {
    const params = new URLSearchParams({ limit: "50" });
    if (query.before) params.set("before", String(query.before));
    if (query.key) params.set("key", query.key);
    if (query.outcome) params.set("outcome", query.outcome);
    return json<RequestPage>(`${ADMIN}/requests?${params.toString()}`, {
      signal,
    });
  },
  request: (id: number, signal?: AbortSignal) =>
    json<RequestRow>(`${ADMIN}/requests/${id}`, { signal }),
  keys: (signal?: AbortSignal) => json<KeyOut[]>(`${ADMIN}/keys`, { signal }),
  createKey: (key: KeyIn) => write<KeyCreated>("POST", `${ADMIN}/keys`, key),
  revokeKey: (name: string) =>
    send(`${ADMIN}/keys/${encodeURIComponent(name)}`, { method: "DELETE" }),
  routes: (signal?: AbortSignal) =>
    json<RouteOut[]>(`${ADMIN}/routes`, { signal }),
  saveRoute: (name: string, route: RouteIn) =>
    write<RouteOut>(
      "PUT",
      `${ADMIN}/routes/${encodeURIComponent(name)}`,
      route,
    ),
  loadtests: (signal?: AbortSignal) =>
    json<LoadTest[]>(`${ADMIN}/loadtests`, { signal }),
};

/** The message for a person, with the request id when there is one. */
export function describe(error: ApiError): string {
  return error.requestId
    ? `${error.message} (request ${error.requestId})`
    : error.message;
}
