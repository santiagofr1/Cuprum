// Typed fetch helpers over the server's API. The types come from its OpenAPI (schema.d.ts).
import type { components, paths } from "./schema";

type Schemas = components["schemas"];
export type Board = Schemas["Board"];
export type Pad = Schemas["Pad"];
export type AppState = Schemas["AppState"];
export type ProjectId = Schemas["ProjectId"];
export type Opened = Schemas["Opened"];
export type Recent = Schemas["Recent"];
export type Folder = Schemas["Folder"];
export type Entry = Schemas["Entry"];
export type Search = Schemas["Search"];
export type Found = Schemas["Found"];

/** The JSON of the 200 answer of a route. */
type Ok<P extends keyof paths, M extends keyof paths[P]> = paths[P][M] extends {
  responses: { 200: { content: { "application/json": infer T } } };
}
  ? T
  : never;

/** An answer that is not 2xx; `message` is the server's own {"error"}. */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly body: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request(url: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(url, init);
  if (response.ok) return response;
  let message = response.statusText || `HTTP ${response.status}`;
  let body: unknown = null;
  try {
    body = await response.json();
    if (body && typeof body === "object" && "error" in body && typeof body.error === "string") message = body.error;
  } catch {
    // not JSON: the status says it
  }
  throw new ApiError(response.status, message, body);
}

async function json<T>(url: string, init?: RequestInit): Promise<T> {
  return (await (await request(url, init)).json()) as T;
}

function post(body: unknown): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

function query(url: string, params: Record<string, string | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) q.set(key, value);
  const text = q.toString();
  return text ? `${url}?${text}` : url;
}

export const getState = () => json<Ok<"/api/state", "get">>("/api/state");
export const getBoard = () => json<Ok<"/api/board", "get">>("/api/board");
export const reload = () => json<Ok<"/api/reload", "post">>("/api/reload", { method: "POST" });
export const open = (path: string) => json<Ok<"/api/open", "post">>("/api/open", post({ path } satisfies Schemas["OpenRequest"]));
export const recent = () => json<Ok<"/api/recent", "get">>("/api/recent");
export const removeRecent = (pro: string) =>
  json<Ok<"/api/recent", "delete">>(query("/api/recent", { pro }), { method: "DELETE" });
export const browse = (dir: string | null, hidden: boolean) =>
  json<Ok<"/api/browse", "get">>(query("/api/browse", { dir, hidden: hidden ? "1" : null }));
export const search = (q: string, root: string | null) =>
  json<Ok<"/api/search", "get">>(query("/api/search", { q, root }));

export async function bugReport(board: boolean): Promise<{ blob: Blob; filename: string }> {
  const response = await request("/api/bug-report", post({ board } satisfies Schemas["BugReportRequest"]));
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1];
  return { blob: await response.blob(), filename: name ?? "cuprum-bug-report.zip" };
}

export const getConfig = () => json<Ok<"/api/config", "get">>("/api/config");
export const putConfig = (body: object) =>
  json<Ok<"/api/config", "put">>("/api/config", { ...post(body), method: "PUT" });
export const importDatasheets = () => json<Ok<"/api/import-datasheets", "post">>("/api/import-datasheets", post({}));
export const previewTree = (body: object) => json<Ok<"/api/tree", "post">>("/api/tree", post(body));
export const runs = () => json<Ok<"/api/results", "get">>("/api/results");
export const runById = (run: string) =>
  json<Ok<"/api/results/{run_id}", "get">>(`/api/results/${encodeURIComponent(run)}`);
export const latestRun = () => json<Ok<"/api/results/latest", "get">>("/api/results/latest");
export const compare = (before: string | null, after: string | null) =>
  json<Ok<"/api/compare", "get">>(query("/api/compare", { before, after }));
export const runSummary = (run: string) =>
  json<Ok<"/api/results/{run_id}/summary", "get">>(`/api/results/${encodeURIComponent(run)}/summary`);
/** The address of a map's picture; with `look`, coloured that way. */
export const mapUrl = (run: string, map: string, look: object | null = null) =>
  query(`/api/results/${encodeURIComponent(run)}/maps/${encodeURIComponent(map)}`,
    Object.fromEntries(Object.entries(look ?? {}).map(([k, v]) => [k, String(v)])));
/** The CSV of a table of a run, for a download link. */
export const tableUrl = (run: string, table: "findings" | "vias" | "drops" | "temperatures") =>
  `/api/results/${encodeURIComponent(run)}/export/${table}.csv`;
export const probe = (run: string, x: number, y: number, layer: string) =>
  json<Ok<"/api/results/{run_id}/probe", "get">>(
    query(`/api/results/${encodeURIComponent(run)}/probe`, { x: String(x), y: String(y), layer }));
export const resistance = (a: string, b: string) =>
  json<Ok<"/api/resistance", "post">>("/api/resistance", post({ a, b } satisfies Schemas["ResistanceRequest"]));
export const checks = () => json<Ok<"/api/checks", "get">>("/api/checks");
export const setSelection = (ids: string[]) =>
  json<Ok<"/api/run-selection", "put">>("/api/run-selection", { ...post({ checks: ids } satisfies Schemas["SelectionRequest"]), method: "PUT" });
export const startRun = (mode: Schemas["RunRequest"]["mode"], whatIf = false) =>
  json<Ok<"/api/run", "post">>("/api/run", post({ mode, what_if: whatIf }));
export const cancelRun = (id: string) => request(`/api/run/${encodeURIComponent(id)}/cancel`, { method: "POST" });
export const getWatch = () => json<Ok<"/api/watch", "get">>("/api/watch");
export const putWatch = (body: Schemas["WatchRequest"]) =>
  json<Ok<"/api/watch", "put">>("/api/watch", { ...post(body), method: "PUT" });
export const accept = (run: string, body: Schemas["AcceptRequest"]) =>
  json<Ok<"/api/results/{run_id}/accept", "post">>(`/api/results/${encodeURIComponent(run)}/accept`, post(body));
export const kicad = () => json<Ok<"/api/kicad", "get">>("/api/kicad");
export const kicadShow = (id: string, run: string) =>
  json<Ok<"/api/kicad/show", "post">>("/api/kicad/show", post({ id, run } satisfies Schemas["KiCadShowRequest"]));
export const kicadMark = (run: string) =>
  json<Ok<"/api/kicad/markers", "post">>("/api/kicad/markers", post({ run } satisfies Schemas["KiCadMarkRequest"]));
export const kicadClear = () => json<Ok<"/api/kicad/markers", "delete">>("/api/kicad/markers", { method: "DELETE" });

export type Rules = Schemas["Rules"];
export const getRules = () => json<Rules>("/api/rules");
export const trustRules = (digest: string) => json<Rules>("/api/rules/trust", post({ digest } satisfies Schemas["TrustRequest"]));
export const untrustRules = () => json<Rules>("/api/rules/trust", { method: "DELETE" });
