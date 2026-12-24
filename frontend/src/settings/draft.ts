// The settings being edited: the structure of cuprum.toml, what the forms do with it and the body of PUT /api/config.
import type { components } from "../api/schema";
import type { WhatIf } from "../stackup/logic";

export type Settings = components["schemas"]["Settings"];
export type Path = (string | number)[];
export type Table = Record<string, unknown> & { proposed?: string[] };

export interface Injection {
  pad?: string;
  x?: number;
  y?: number;
  layer?: string;
  amps: number;
}

export interface Case {
  name: string;
  net: string;
  injections: Injection[];
  fault_amps?: number;
  scenario?: string;
  proposed?: string[];
}

export interface Draft {
  environment: Table;
  corners: Table;
  nets: Record<string, Table>;
  currents: Case[];
  parts: Record<string, Table>;
  heatsinks: Record<string, Table>;
  measurements: Record<string, Table>;
  sources: Record<string, Table>;
  regulators: Record<string, Table>;
  loads: Record<string, Table>;
  links: Record<string, Table>;
  insulation: Table;
  barriers: Record<string, Table>;
  /** [filters."check.id"]: {include, exclude} lists of patterns. */
  filters: Record<string, Table>;
  /** Zones of the enclosure, the screws and the mounting holes (the mechanics checks). */
  enclosure: Record<string, Table>;
  mounting: Table;
  holes: Record<string, Table>;
  /** Thicknesses of a what-if run: {copper_um: {layer}, dielectric_mm: {name}}. */
  what_if?: WhatIf;
}

/** The tables of the power tree. */
export const TREE = ["sources", "regulators", "loads", "links"] as const;
export type Group = (typeof TREE)[number];
export const TREE_REQUIRED: Partial<Record<Group, string[]>> = {
  sources: ["supply", "ground", "volts"],
  loads: ["supply", "ground", "amps"],
};

/** A value as the server resolved it: what the form shows while the draft says nothing. */
export interface State {
  value: unknown;
  source: string;
  why: string;
  /** Say `source` though there is no value: an optional field, or one taken from somewhere the form does not see. */
  keep?: boolean;
}

export function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/** Canonical string of a JSON value (sorted keys), to compare drafts. */
export function canon(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canon).join(",")}]`;
  if (value && typeof value === "object") {
    const o = value as Record<string, unknown>;
    return `{${Object.keys(o).sort().map((k) => `${JSON.stringify(k)}:${canon(o[k])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

const given = (v: unknown) => v !== undefined && v !== null;

// the `proposed` marks of a table, for the values it still has
function keepMarks<T extends object>(out: T, src: { proposed?: string[] } | undefined): T {
  const marks = (src?.proposed || []).filter((k) => k in out);
  if (marks.length) (out as { proposed?: string[] }).proposed = marks;
  return out;
}

/** Draft -> what the server stores: no empty tables, no zero fault current. */
export function normalize(d: Partial<Draft>): Draft {
  const out: Draft = {
    environment: {}, corners: {}, nets: {}, currents: [], parts: {}, heatsinks: {},
    measurements: {}, sources: {}, regulators: {}, loads: {}, links: {}, insulation: {}, barriers: {}, filters: {},
    enclosure: {}, mounting: {}, holes: {},
  };
  for (const [k, v] of Object.entries(d.environment || {})) {
    if (!given(v) || k === "proposed") continue;
    if (k === "copper_um") {
      const cu = Object.fromEntries(Object.entries(v as object).filter(([, x]) => given(x)));
      if (Object.keys(cu).length) out.environment[k] = cu;
    } else out.environment[k] = v;
  }
  keepMarks(out.environment, d.environment);
  for (const [k, v] of Object.entries(d.corners || {})) if (k !== "proposed" && given(v)) out.corners[k] = v;
  keepMarks(out.corners, d.corners);
  for (const key of ["nets", "parts", "heatsinks", "holes"] as const) {
    for (const [name, s] of Object.entries(d[key] || {})) {
      const f = Object.fromEntries(Object.entries(s).filter(([k, v]) => k !== "proposed" && given(v))) as Table;
      if (Object.keys(f).length) out[key][name] = keepMarks(f, s);
    }
  }
  for (const key of TREE) {
    for (const [name, s] of Object.entries(d[key] || {})) {
      const f = Object.fromEntries(Object.entries(s).filter(([k, v]) => k !== "proposed" && given(v))) as Table;
      // a source or a load without values is still there (saving says what it needs); the others say nothing
      if (Object.keys(f).length || key === "sources" || key === "loads") out[key][name] = keepMarks(f, s);
    }
  }
  for (const [k, v] of Object.entries(d.insulation || {})) if (k !== "proposed" && given(v)) out.insulation[k] = v;
  keepMarks(out.insulation, d.insulation);
  for (const [k, v] of Object.entries(d.mounting || {})) if (k !== "proposed" && given(v)) out.mounting[k] = v;
  keepMarks(out.mounting, d.mounting);
  for (const [name, s] of Object.entries(d.enclosure || {})) {
    // a zone without values is still there: saving says what it needs
    const f = Object.fromEntries(Object.entries(s).filter(([k, v]) => k !== "proposed" && given(v))) as Table;
    out.enclosure[name] = keepMarks(f, s);
  }
  for (const [name, s] of Object.entries(d.barriers || {})) {
    // a barrier without values is still there: saving says what it needs
    const f = Object.fromEntries(Object.entries(s).filter(([k, v]) => k !== "proposed" && given(v))) as Table;
    out.barriers[name] = keepMarks(f, s);
  }
  for (const [name, s] of Object.entries(d.measurements || {})) {
    // one without values is still there: saving says what it needs
    const f = Object.fromEntries(Object.entries(s).filter(([k, v]) => k !== "proposed" && given(v))) as Table;
    out.measurements[name] = keepMarks(f, s);
  }
  for (const [id, s] of Object.entries(d.filters || {})) {
    const f: Table = {};
    for (const side of ["include", "exclude"] as const) {
      const patterns = ((s[side] as string[] | null | undefined) ?? []).map((p) => p.trim()).filter(Boolean);
      if (patterns.length) f[side] = patterns;
    }
    if (Object.keys(f).length) out.filters[id] = keepMarks(f, s);
  }
  const whatIf = Object.fromEntries(Object.entries(d.what_if || {})
    .map(([k, v]) => [k, Object.fromEntries(Object.entries(v as object).filter(([, x]) => given(x)))])
    .filter(([, v]) => Object.keys(v as object).length));
  if (Object.keys(whatIf).length) out.what_if = whatIf;
  for (const c of d.currents || []) {
    const o: Case = { name: c.name, net: c.net, injections: c.injections.map((i) => ({ ...i })) };
    if (c.fault_amps || c.proposed?.includes("fault_amps")) o.fault_amps = c.fault_amps || 0;
    if (c.scenario && c.scenario !== "main") o.scenario = c.scenario;
    out.currents.push(keepMarks(o, c));
  }
  return out;
}

export function isDirty(draft: Draft, declared: unknown): boolean {
  return canon(normalize(draft)) !== canon(normalize(declared as Partial<Draft>));
}

/** The body of PUT /api/config: a table of the tree, of the isolation, of the filters or of the mechanics goes only when it differs from the loaded one
 *  ({} when its last entry was removed), and the server keeps the saved one otherwise. */
export function saveBody(draft: Draft, declared: unknown): Partial<Draft> {
  const out: Partial<Draft> = normalize(draft);
  const loaded = normalize(declared as Partial<Draft>);
  for (const key of [...TREE, "insulation", "barriers", "filters", "measurements", "enclosure", "mounting", "holes"] as const) if (canon(out[key]) === canon(loaded[key])) delete out[key];
  // as the tables of the tree: sent only when it changed, {} when it was cleared
  if (canon(out.what_if) === canon(loaded.what_if)) delete out.what_if;
  else out.what_if ??= {};
  return out;
}

/** The body of POST /api/tree: the four tables, without the entries the server would refuse as incomplete. */
export function previewBody(draft: Draft): Pick<Draft, Group> {
  const all = normalize(draft);
  const complete = (key: Group, t: Table) =>
    (TREE_REQUIRED[key] ?? []).every((k) => k in t) && (key !== "links" || "a" in t === "b" in t);
  return Object.fromEntries(TREE.map((key) =>
    [key, Object.fromEntries(Object.entries(all[key]).filter(([, t]) => complete(key, t)))])) as Pick<Draft, Group>;
}

// ---- access by path: arrays of keys and indices ----
type Node = Record<string | number, unknown>;

export function getPath(root: object, path: Path): unknown {
  let o: unknown = root;
  for (const k of path) {
    if (!given(o)) return undefined;
    o = (o as Node)[k];
  }
  return o;
}

// ---- proposed values: `proposed` of their table names the keys ----
export function markAt(path: Path): { table: Path; key: string } {
  if (path[0] === "environment" && path[1] === "copper_um") return { table: ["environment"], key: "copper_um" };
  return { table: path.slice(0, -1), key: String(path[path.length - 1]) };
}

export function isProposed(draft: Draft, path: Path): boolean {
  const { table, key } = markAt(path);
  return !!(getPath(draft, [...table, "proposed"]) as string[] | undefined)?.includes(key);
}

/** Confirmed, or changed: no longer proposed. */
export function unmark(draft: Draft, path: Path): void {
  if (!isProposed(draft, path)) return;
  const { table, key } = markAt(path);
  const t = getPath(draft, table) as Table;
  t.proposed = t.proposed!.filter((k) => k !== key);
  if (!t.proposed.length) delete t.proposed;
}

// the citation of a datasheet value goes with the value it was of
function dropCite(draft: Draft, path: Path): void {
  if (path[0] !== "parts") return;
  const cite = draft.parts[String(path[1])]?.cite as Record<string, string> | undefined;
  if (!cite) return;
  delete cite[String(path[2])];
  if (!Object.keys(cite).length) delete draft.parts[String(path[1])].cite;
}

export function setPath(draft: Draft, path: Path, value: unknown): void {
  if (getPath(draft, path) !== value) dropCite(draft, path);
  unmark(draft, path);
  let o = draft as unknown as Node;
  path.slice(0, -1).forEach((k, i) => {
    if (o[k] === undefined) o[k] = typeof path[i + 1] === "number" ? [] : {};
    o = o[k] as Node; // read again: the draft may be a proxy
  });
  o[path[path.length - 1]] = value;
}

export function unsetPath(draft: Draft, path: Path): void {
  dropCite(draft, path);
  unmark(draft, path);
  const parent = getPath(draft, path.slice(0, -1)) as Node | undefined;
  if (parent) delete parent[path[path.length - 1]];
}

/** Back to what a path held, with the proposed mark it had. */
export function restore(draft: Draft, path: Path, value: unknown, proposed: boolean): void {
  if (value === undefined) unsetPath(draft, path);
  else setPath(draft, path, value);
  if (!proposed || isProposed(draft, path)) return;
  const { table, key } = markAt(path);
  const t = getPath(draft, table) as Table | undefined;
  if (t) t.proposed = [...(t.proposed ?? []), key];
}

/** "Confirm" of one field: no longer proposed, and a value only the server has is now declared. */
export function confirmValue(draft: Draft, path: Path, state: State): void {
  if (isProposed(draft, path)) unmark(draft, path);
  if (getPath(draft, path) === undefined && given(state.value)) setPath(draft, path, state.value);
}

/** What a field shows: the draft over what the server resolved. `loaded` is the declared structure of the file. */
export function fieldView(draft: Draft, loaded: object, path: Path, state: State): State {
  const own = getPath(draft, path);
  const before = getPath(loaded, path);
  const value = own !== undefined ? own : state.value;
  if (isProposed(draft, path)) {
    return { value, source: "proposed", why: "proposed by an agent or an accepted suggestion: change it, or confirm it and save" };
  }
  if (own !== undefined) return { value, source: "declared", why: canon(own) === canon(before) ? state.why : "edited" };
  // the cases move when one is deleted: their index says nothing about what was there
  if (before !== undefined && path[0] !== "currents") return { value: null, source: "missing", why: "removed: the file will not say it" };
  return given(value) || state.keep ? { value: value ?? null, source: state.source, why: state.why } : { value: null, source: "missing", why: state.why };
}

/** The values of the forms that nothing gives (source "missing") and the draft does not give either. */
export function missingCount(config: Settings, draft: Draft): number {
  let n = 0;
  const count = (path: Path, state: State) => {
    if (state.source === "missing" && getPath(draft, path) === undefined) n++;
  };
  for (const [k, s] of Object.entries(config.environment)) count(["environment", k], s);
  for (const [k, s] of Object.entries(config.corners)) count(["corners", k], s);
  for (const row of config.stackup) count(["environment", "copper_um", row.layer], row.copper_um);
  for (const net of config.nets) for (const k of ["kind", "v_max"] as const) count(["nets", net.name, k], net[k]);
  for (const p of config.parts) {
    const mounted = (getPath(draft, ["parts", p.ref, "heatsink"]) ?? p.heatsink.value) === true;
    for (const k of ["power_w", "heatsink", "t_max_c"] as const) count(["parts", p.ref, k], p[k]);
    for (const k of mounted ? (["theta_jc", "theta_cs"] as const) : (["theta_jb"] as const)) count(["parts", p.ref, k], p[k]);
  }
  for (const key of TREE) {
    for (const table of Object.values(draft[key])) {
      n += (TREE_REQUIRED[key] ?? []).filter((k) => !given(table[k])).length;
      if (key === "links" && given(table.a) !== given(table.b)) n++;
    }
  }
  return n;
}

/** The server's error paths. */
export const P = {
  env: (k: string) => `environment.${k}`,
  corner: (k: string) => `corners.${k}`,
  net: (n: string, k: string) => `nets."${n}".${k}`,
  part: (r: string, k: string) => `parts.${r}.${k}`,
  heatsink: (n: string, k: string) => `heatsinks.${n}.${k}`,
  load: (n: string, k: string) => `loads.${n}.${k}`,
  insulation: (k: string) => `insulation.${k}`,
  barrier: (n: string, k: string) => `barriers.${n}.${k}`,
  measurement: (n: string, k: string) => `measurements.${n}.${k}`,
  zone: (n: string, k: string) => `enclosure.${n}.${k}`,
  mounting: (k: string) => `mounting.${k}`,
  hole: (r: string, k: string) => `holes.${r}.${k}`,
  filterTable: (id: string) => `filters."${id}"`,
  filter: (id: string, k: string) => `filters."${id}".${k}`,
  cur: (i: number, rest = "") => `currents[${i}]${rest}`,
  inj: (i: number, j: number, rest = "") => `currents[${i}].injections[${j}]${rest}`,
};
