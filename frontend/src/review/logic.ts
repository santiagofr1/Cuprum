// The Review step without the DOM: groups and their status, the findings in order with their numbers, filters, the
// estimate of a run and the map a group opens with.
import type { components } from "../api/schema";

type Schemas = components["schemas"];
export type Run = Schemas["Run"];
export type CheckRow = Schemas["CheckRow"];
export type Finding = Schemas["Finding"];
export type Overlay = Schemas["Overlay"];
export type PlannedCheck = Schemas["PlannedCheck"];
export type Severity = Finding["severity"];
export type Status = CheckRow["status"] | "queued" | "running";

/** One check as the lists show it: from the plan, with the state of the run in progress or of the latest results. */
export interface Row {
  id: string;
  group: string;
  title: string;
  status?: Status;
  summary?: string;
  elapsed_s?: number;
  findings: Finding[];
  overlays: Overlay[];
  data?: Record<string, unknown>;
}

export interface Numbered {
  n: number;
  check: Row;
  finding: Finding;
}

export interface Filters {
  severity: Record<Severity, boolean>;
  newOnly: boolean;
  accepted: boolean;
}

export const allFilters = (): Filters => ({ severity: { error: true, warning: true, info: true }, newOnly: false, accepted: true });

export const STATUSES = ["fail", "warn", "pass", "info", "skipped", "notrun"] as const;
const SEVERITY_ORDER: Record<Severity, number> = { error: 0, warning: 1, info: 2 };

/** The tab a need names (0 Environment, 1 Nets, 2 Currents, 3 Parts) as a tab of Setup. */
const SETUP_TAB = [1, 2, 6, 3];
export const setupTab = (tab: number | null | undefined): number | null =>
  tab === null || tab === undefined ? null : (SETUP_TAB[tab] ?? null);

/** "12 of 40 nets": how much of the board a check judges. */
export const coverageText = (c: { covered: number; total: number }, objects: string): string =>
  `covers ${c.covered} of ${c.total} ${c.total === 1 ? objects.replace(/s$/, "") : objects}`;

export const groupsOf = (checks: { group: string }[]): string[] => [...new Set(checks.map((c) => c.group))];

/** The rows of the plan (so unticked and never run checks count too), with what `state` says of each. */
export function rowsOf(plan: { id: string; group: string; title: string }[], state: { id: string }[]): Row[] {
  const known = new Map(state.map((c) => [c.id, c as Partial<Row>]));
  return plan.map((c) => ({
    findings: [], overlays: [], ...known.get(c.id), id: c.id, group: c.group, title: c.title,
  }));
}

/** fail over warn over pass / info; "running" while one is; "skipped" when nothing else; "notrun" when nothing ran. */
export function groupStatus(rows: Row[]): Status {
  const has = (s: Status) => rows.some((r) => r.status === s);
  if (has("running")) return "running";
  return (["fail", "warn", "pass", "info", "queued", "skipped"] as const).find(has) ?? "notrun";
}

export function groupLabel(rows: Row[]): string {
  const status = groupStatus(rows);
  const count = (severity: Severity, check: Status) =>
    rows.reduce((n, r) => n + r.findings.filter((f) => f.severity === severity).length, 0) ||
    rows.filter((r) => r.status === check).length;
  if (status === "fail") return `${count("error", "fail")} fail`;
  if (status === "warn") return `${count("warning", "warn")} warn`;
  if (status === "info") return `${count("info", "info")} info`;
  return { pass: "Pass", skipped: "Skipped", notrun: "Not run", running: "Running", queued: "Queued" }[status];
}

const COUNTED: Record<string, string> = {
  fail: "failed", warn: "with warnings", pass: "passed", info: "for information", skipped: "skipped", notrun: "not run",
  queued: "queued", running: "running",
};

export function groupSummary(group: string, rows: Row[]): string {
  const counts = Object.keys(COUNTED).map((s) => [s, rows.filter((r) => (r.status ?? "notrun") === s).length] as const)
    .filter(([, n]) => n);
  const text = counts.map(([s, n], i) => `${i ? n : `${n} check${n === 1 ? "" : "s"}`} ${COUNTED[s]}`).join(", ");
  const findings = rows.flatMap((r) => r.findings);
  const worst = findings.find((f) => f.severity === "error") ?? findings.find((f) => f.severity === "warning");
  return `${group}: ${text}.` + (worst ? ` Most urgent: ${worst.message.replace(/\.$/, "")}.` : "");
}

/** The line under a check's title: its summary, and why when it did not run. */
export function checkNote(row: Row): string {
  if (!row.status) return "Not run: no result yet";
  if (row.status === "queued") return "Waiting";
  if (row.status === "running") return "Running";
  if (row.status === "skipped") return `Skipped: ${row.summary ?? ""}`;
  if (row.status === "notrun") return `Not run: ${row.summary ?? ""}`;
  return row.summary ?? "";
}

/** The findings of one group, numbered: the checks that failed first, in each one the errors first. */
export function numbered(rows: Row[]): Numbered[] {
  const rank = (r: Row) => (STATUSES as readonly string[]).indexOf(r.status ?? "") + 1 || STATUSES.length + 1;
  return [...rows].sort((a, b) => rank(a) - rank(b))
    .flatMap((check) => [...check.findings]
      .sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])
      // runs written before findings had ids: the lists are keyed by them
      .map((finding, i) => ({ check, finding: finding.id ? finding : { ...finding, id: `${check.id}#${i}` } })))
    .map((x, i) => ({ n: i + 1, ...x }));
}

/** Why a finding is accepted: from the run, or from an [[accept]] written since. */
export function acceptedReason(f: Finding, accepted: Record<string, unknown>[] = []): string | null {
  const inRun = (f.data as { accepted?: unknown } | undefined)?.accepted;
  if (typeof inRun === "string") return inRun;
  const entry = accepted.find((a) => String(a.id) === f.id && a.reason);
  return entry ? String(entry.reason) : null;
}

export function filtered(list: Numbered[], filters: Filters, accepted: Record<string, unknown>[] = []): Numbered[] {
  return list.filter(({ finding: f }) => filters.severity[f.severity] && (!filters.newOnly || !!f.new) &&
    (filters.accepted || acceptedReason(f, accepted) === null));
}

/** The id `by` places from the selected one, around the ends; the first (or last) when none is selected. */
export function step(list: Numbered[], selected: string | null, by: 1 | -1): string | null {
  if (!list.length) return null;
  const at = list.findIndex((x) => x.finding.id === selected);
  const next = at < 0 ? (by > 0 ? 0 : list.length - 1) : (at + by + list.length) % list.length;
  return list[next].finding.id;
}

/** The sentence that names the finding, and what follows it. */
export function findingText(message: string): { title: string; body: string } {
  const cut = /(?:;|(?<=[^A-Z])\.) +/.exec(message);
  if (!cut) return { title: message, body: "" };
  const rest = message.slice(cut.index + cut[0].length);
  return { title: message.slice(0, cut.index), body: rest.charAt(0).toUpperCase() + rest.slice(1) };
}

/** Does the finding name anything on the board. */
export function hasPlace(f: Finding): boolean {
  const w = f.where;
  const d = f.data as { components?: unknown[]; nets?: unknown[] };
  return !!(w.refs?.length || w.net || d.components?.length || d.nets?.length || typeof w.x === "number");
}

export interface Footprint {
  ref: string;
  bbox: readonly number[];
}

/** Where the marker of a finding goes: its position, or else the middle of its first part; null without either. */
export function place(f: Finding, footprints: Footprint[]): { x: number; y: number } | null {
  const { x, y, refs } = f.where;
  if (typeof x === "number" && typeof y === "number") return { x, y };
  const part = footprints.find((p) => refs?.includes(p.ref));
  return part ? { x: (part.bbox[0] + part.bbox[2]) / 2, y: (part.bbox[1] + part.bbox[3]) / 2 } : null;
}

// ---- the checks to run ----
export interface Change {
  ids: string[];
  on: boolean;
}

/** Ids ticked now: the saved selection plus the changes still on their way to the server. */
export function selectedIds(plan: PlannedCheck[], pending: Change[] = []): Set<string> {
  const on = new Set(plan.filter((c) => c.selectable && c.selected).map((c) => c.id));
  for (const p of pending) for (const id of p.ids) if (p.on) on.add(id); else on.delete(id);
  return on;
}

export interface Estimate {
  picked: number;
  total: number;
  /** Seconds of those that ran before; null when none did. */
  seconds: number | null;
  partial: boolean;
}

export function estimate(plan: PlannedCheck[], on: Set<string>, mode: "quick" | "full" = "full"): Estimate {
  const all = plan.filter((c) => c.selectable && !c.blocked && (mode === "full" || c.quick));
  const picked = all.filter((c) => on.has(c.id));
  const known = picked.filter((c) => typeof c.last_elapsed_s === "number");
  return {
    picked: picked.length, total: all.length, partial: known.length < picked.length,
    seconds: known.length ? known.reduce((sum, c) => sum + c.last_elapsed_s!, 0) : null,
  };
}

export const seconds = (t: number): string => (t < 10 ? t.toFixed(1) : String(Math.round(t)));

export function estimateText(e: Estimate): string {
  const time = !e.picked ? "" : e.seconds === null ? ", time unknown"
    : `, about ${seconds(e.seconds)} s${e.partial ? " (some unknown)" : ""}`;
  return `${e.picked} of ${e.total} checks${time}`;
}

export function runLabel(mode: "quick" | "full", e: Estimate): string {
  return `Run ${mode}${e.seconds === null ? "" : ` · ${seconds(e.seconds)} s`}`;
}

/** "Full run · 15:02 · up to date"; `modified` and the start of the run in seconds, `modified` from the server. */
export function boardState(run: Run | null, modified: number | null): string {
  if (!run) return "No results yet";
  const at = new Date(run.started);
  const hour = `${String(at.getHours()).padStart(2, "0")}:${String(at.getMinutes()).padStart(2, "0")}`;
  const name = run.mode === "quick" ? "Quick run" : "Full run";
  // `started` has no fraction of a second
  const changed = modified !== null && modified > at.getTime() / 1000 + 1;
  return `${name} · ${hour} · ${changed ? "changed since the last run" : "up to date"}`;
}

// ---- maps ----
const MAP_KIND: Record<string, string> = { Thermal: "temperature:", Current: "density:", Voltage: "potential:", Switching: "hotloop:" };

export type GroupMap = Overlay & { check: string };

export const mapsOf = (rows: Row[]): GroupMap[] => rows.flatMap((c) => c.overlays.map((o) => ({ ...o, check: c.title })));

/** The map a group opens with: the first of its kind, on F.Cu when that scenario or case has it. */
export function defaultMap(group: string, maps: GroupMap[]): GroupMap | null {
  const kind = maps.filter((o) => o.id.startsWith(MAP_KIND[group] ?? ""));
  const first = kind[0] ?? maps[0];
  if (!first) return null;
  return kind.find((o) => o.case === first.case && o.layer === "F.Cu") ?? first;
}

/**
 * The map to put beside `first` until another is chosen: the same quantity of the same case in another layer, else any
 * other map of that quantity, else any other.
 */
export function partnerMap(first: GroupMap | null, maps: GroupMap[]): GroupMap | null {
  if (!first) return null;
  const quantity = (o: GroupMap) => o.id.split(":")[0];
  const others = maps.filter((o) => o.id !== first.id);
  const same = others.filter((o) => quantity(o) === quantity(first));
  return same.find((o) => o.case === first.case) ?? same[0] ?? others[0] ?? first;
}

export const mapLabel = (o: GroupMap): string =>
  [o.check + (o.id.startsWith("selfheat") ? " (copper self-heating)" : ""), o.case, o.layer].filter(Boolean).join(" · ");
