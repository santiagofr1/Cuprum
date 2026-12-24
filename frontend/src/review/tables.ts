// What the tables of a group show: part temperatures, the energy balance, the voltage budget and the power tree of the
// last run.
import type { Row } from "./logic";

const WARN_MARGIN_K = 10; // the same margin the junction check warns under

const dataOf = <T>(rows: Row[], id: string) => rows.find((r) => r.id === id)?.data as T | undefined;

// ---- part temperatures (thermal.junction) ----
interface JunctionRow {
  ref: string;
  scenario: string;
  kind: string;
  theta_jb?: number | null;
  t_junction?: number | null;
  t_max: number;
  missing?: string[];
}

export interface Part {
  ref: string;
  temp: number | null;
  limit: number;
  margin: number | null;
  kind: string;
  status: "pass" | "warn" | "fail";
  note: string;
}

const KINDS: Record<string, string> = { junction: "junction", board: "board only", sink: "heatsink junction" };

/** One entry per part, its worst scenario; computed ones by margin, then the ones not computed. */
export function thermalParts(rows: Row[]): Part[] {
  const data = dataOf<{ rows?: JunctionRow[] }>(rows, "thermal.junction")?.rows ?? [];
  const scenarios = new Set(data.map((r) => r.scenario)).size;
  const out = [...new Set(data.map((r) => r.ref))].map((ref): Part => {
    const mine = data.filter((r) => r.ref === ref);
    const done = mine.filter((r) => typeof r.t_junction === "number")
      .sort((a, b) => (a.t_max - a.t_junction!) - (b.t_max - b.t_junction!));
    const left = mine.filter((r) => typeof r.t_junction !== "number");
    const r = done[0] ?? left[0];
    const margin = done.length ? r.t_max - r.t_junction! : null;
    const kind = KINDS[r.kind === "sink" ? "sink" : r.theta_jb ? "junction" : "board"];
    // a part with a scenario left to compute never passes
    const status = margin !== null && margin < 0 ? "fail" : margin === null || left.length || margin < WARN_MARGIN_K ? "warn" : "pass";
    const note = [done.length && scenarios > 1 ? `worst in scenario '${r.scenario}'` : "",
      done.length && left.length ? `not computed in ${left.map((x) => x.scenario).join(", ")}` : "",
      ...new Set(left.map((x) => `missing ${(x.missing ?? []).join("; ")}`))].filter(Boolean).join("; ");
    return { ref, temp: done.length ? r.t_junction! : null, limit: r.t_max, margin, kind, status, note };
  });
  return out.sort((a, b) => (a.margin ?? Infinity) - (b.margin ?? Infinity) || a.ref.localeCompare(b.ref, undefined, { numeric: true }));
}

// ---- voltage budget (voltage.budget) ----
interface BudgetRow {
  load: string;
  scenario: string;
  status: string;
  reason?: string;
  nominal_v: number;
  effective_v: number;
  feeder: string;
  drop_mv: number;
  margin_mv: number | null;
  supply_mv: number;
  return_mv: number;
  links_mv: number;
  accuracy_mv: number;
  sensed?: boolean;
  too_high?: boolean;
  high_v: number;
}

const mv = (v: number) => String(+v.toFixed(Math.abs(v) < 10 ? 2 : 1) + 0);

export interface BudgetLine {
  load: string;
  status: string;
  dot: string;
  name: string;
  voltage: string;
  drop: string;
  margin: string;
  note: string;
}

export function budgetLines(rows: Row[]): BudgetLine[] {
  const data = dataOf<{ rows?: BudgetRow[] }>(rows, "voltage.budget")?.rows ?? [];
  const several = new Set(data.map((r) => r.scenario)).size > 1;
  return data.map((r) => {
    const known = r.status !== "none";
    const note = !known ? `not evaluated: ${r.reason}` : [`${+r.nominal_v.toPrecision(5)} V from ${r.feeder}`,
      `supply ${mv(r.supply_mv)}, return ${mv(r.return_mv)}, links ${mv(r.links_mv)}, accuracy ${mv(r.accuracy_mv)} mV` +
      (r.sensed ? ", after remote sense" : ""),
      r.too_high ? `can reach ${+r.high_v.toPrecision(5)} V, above its tolerance` : ""].filter(Boolean).join("; ");
    return {
      load: r.load, status: r.status, dot: known ? r.status : "warn", name: several ? `${r.load} (${r.scenario})` : r.load,
      voltage: known ? r.effective_v.toFixed(3) : "-", drop: known ? mv(r.drop_mv) : "-",
      margin: !known ? "-" : r.margin_mv === null ? "no limit" : mv(r.margin_mv), note,
    };
  });
}

// ---- energy balance (thermal.map) ----
interface Balance {
  in: { parts: number; copper: number; via_barrels: number };
  in_total: number;
  out: Record<"top_convection" | "top_radiation" | "bottom_convection" | "bottom_radiation" | "part_cases", number>;
  out_total: number;
  error: number;
  unplaced: number;
  not_included: { outside_outline: number; parts_not_applied: Record<string, number>; heatsinks: string[] };
}

export interface BalanceLine {
  label: string;
  value?: string;
  kind?: "section" | "total" | "bad";
}

/** Watts to 3 significant digits (the same as the findings). */
const watts = (v: number) => (v === 0 ? "0" : String(+v.toPrecision(3)));

export function balanceBlocks(rows: Row[]): { scenario: string; lines: BalanceLine[] }[] {
  const scenarios = dataOf<{ scenarios?: Record<string, { balance?: Balance }> }>(rows, "thermal.map")?.scenarios ?? {};
  return Object.entries(scenarios).filter(([, d]) => d.balance).map(([scenario, d]) => {
    const b = d.balance!, o = b.out, n = b.not_included;
    const refs = Object.entries(n.parts_not_applied);
    const line = (label: string, value: string, kind?: BalanceLine["kind"]): BalanceLine => ({ label, value, kind });
    const lines: BalanceLine[] = [
      { label: "In", kind: "section" }, line("Parts", watts(b.in.parts)), line("Copper", watts(b.in.copper)), line("Via barrels", watts(b.in.via_barrels ?? 0)),
      line("Total", watts(b.in_total), "total"),
      ...(Math.abs(b.unplaced) > 1e-6 ? [line("Not placed by the solver", watts(b.unplaced), "bad")] : []),
      { label: "Out", kind: "section" }, line("Top, convection", watts(o.top_convection)),
      line("Top, radiation", watts(o.top_radiation)), line("Bottom, convection", watts(o.bottom_convection)),
      line("Bottom, radiation", watts(o.bottom_radiation)),
      ...(o.part_cases ? [line("Part cases to air", watts(o.part_cases))] : []), line("Total", watts(b.out_total), "total"),
      line("Error", `${+(b.error * 100).toPrecision(3)} %`, b.error > 0.01 ? "bad" : undefined),
      { label: "Not included in the board", kind: "section" },
      line("Copper loss outside the outline", watts(n.outside_outline)),
      line("Parts without a pad in the outline", refs.length ? refs.map(([r, w]) => `${r} ${watts(w)}`).join(", ") : "none"),
      line("Parts on a heatsink", n.heatsinks.length ? n.heatsinks.join(", ") : "none"),
    ];
    return { scenario, lines };
  });
}

// ---- vias and plated holes (current.vias) ----
export const VIAS_SHOWN = 100;
const WARN_RATIO = 0.8; // the same the check warns over

export interface Via {
  kind: string;
  label: string;
  x: number;
  y: number;
  net: string;
  layers: string[];
  drill_mm: number;
  amps: number;
  allowed_amps: number;
  ratio: number;
  case: string;
}

export interface ViaLine extends Via {
  name: string;
  status: "pass" | "warn" | "fail";
}

/** The largest current first. `old`: the check ran but the run is from before it kept them. */
export function viaTable(rows: Row[]): { lines: ViaLine[]; old: boolean } {
  const check = rows.find((r) => r.id === "current.vias");
  const data = (check?.data as { rows?: Via[] } | undefined)?.rows;
  const lines = [...(data ?? [])].sort((a, b) => b.amps - a.amps || b.ratio - a.ratio).map((v): ViaLine => ({
    ...v, name: v.kind === "via" ? "via" : v.label,
    status: v.ratio > 1 ? "fail" : v.ratio > WARN_RATIO ? "warn" : "pass",
  }));
  return { lines, old: !data && ["pass", "warn", "fail"].includes(check?.status ?? "") };
}

// ---- power tree (current.tree), read only ----
interface Node {
  id: string;
  kind: string;
  label: string;
  net?: string | null;
  volts: number | null;
  parent: string | null;
  ground?: boolean;
  source: string;
  why?: string;
  amps: Record<string, number | null>;
  amps_out: Record<string, number | null>;
  watts: Record<string, number | null>;
}

export interface TreeLine {
  id: string;
  depth: number;
  kind: string;
  label: string;
  where: string;
  source: string;
  why: string;
  values: string[];
}

export interface TreeSection {
  title: string;
  lines: TreeLine[];
}

const LOST: Record<string, string> = { source: "gives", regulator: "dissipates", load: "takes", link: "loses" };

/** Source -> links -> regulators -> loads as indented lines; then the ground return and what nothing feeds. */
export function treeSections(rows: Row[]): TreeSection[] {
  const data = dataOf<{ nodes?: Node[]; scenarios?: string[] }>(rows, "current.tree");
  const nodes = data?.nodes ?? [];
  if (!nodes.length) return [];
  const scenarios = data!.scenarios ?? [];
  const value = (v: number | null | undefined, unit: string) =>
    v === null || v === undefined ? "not computed" : `${+v.toPrecision(3)} ${unit}`;
  const text = (n: Node, s: string) => [scenarios.length > 1 ? `${s}:` : "",
    n.kind === "regulator" ? `in ${value(n.amps[s], "A")}, out ${value(n.amps_out[s], "A")},` : `${value(n.amps[s], "A")},`,
    n.kind === "link" && n.watts[s] === null ? "loss unknown" : `${LOST[n.kind]} ${value(n.watts[s], "W")}`].filter(Boolean).join(" ");
  const seen = new Set<string>();
  const block = (n: Node, depth: number): TreeLine[] => {
    if (seen.has(n.id)) return [];
    seen.add(n.id);
    const line: TreeLine = {
      id: n.id, depth, kind: n.kind, label: n.label,
      where: [n.net, n.volts === null ? "" : `${+n.volts.toPrecision(4)} V`].filter(Boolean).join(" · "),
      source: n.source, why: n.why ?? "", values: scenarios.map((s) => text(n, s)),
    };
    return [line, ...nodes.filter((c) => c.parent === n.id).flatMap((c) => block(c, depth + 1))];
  };
  const roots = nodes.filter((n) => n.kind === "source").flatMap((n) => block(n, 0));
  const returns = nodes.filter((n) => n.ground).flatMap((n) => block(n, 0));
  const unfed = nodes.filter((n) => n.kind !== "source" && !nodes.some((p) => p.id === n.parent)).flatMap((n) => block(n, 0));
  const rest = [...unfed, ...nodes.filter((n) => !seen.has(n.id)).flatMap((n) => block(n, 0))];
  return [{ title: "", lines: roots }, { title: "Links in the ground return", lines: returns },
    { title: "Not fed by anything in the tree", lines: rest }].filter((s) => s.lines.length);
}
