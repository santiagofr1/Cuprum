// What the last run found out about temperatures (thermal.map and thermal.junction data).
import type { components } from "../api/schema";

export type Run = components["schemas"]["Run"];

export interface Scenario {
  parts?: Record<string, { t_board: number }>;
  h?: { model: string; top: number; bottom: number };
}

export interface SinkRow {
  kind: string;
  ref: string;
  sink: string;
  scenario: string;
  t_junction?: number | null;
  t_case: number;
  t_sink: number;
  t_max: number;
  missing: string[];
}

const dataOf = (run: Run | null, id: string) =>
  (run?.checks as { id: string; data?: unknown }[] | undefined)?.find((c) => c.id === id)?.data as
    { scenarios?: Record<string, Scenario>; rows?: SinkRow[] } | undefined;

export function thermalScenarios(run: Run | null): Record<string, Scenario> | null {
  const sc = dataOf(run, "thermal.map")?.scenarios;
  return sc && Object.keys(sc).length ? sc : null;
}

export const sinkRows = (run: Run | null): SinkRow[] =>
  (dataOf(run, "thermal.junction")?.rows || []).filter((r) => r.kind === "sink");

/** Board temperature under a part: the hottest over the scenarios, with the scenario it comes from. */
export function boardTemp(scenarios: Record<string, Scenario> | null, ref: string): { t: number; scenario: string } | null {
  let best: { t: number; scenario: string } | null = null;
  for (const [name, s] of Object.entries(scenarios || {})) {
    const p = s.parts?.[ref];
    if (p && (!best || p.t_board > best.t)) best = { t: p.t_board, scenario: name };
  }
  return best;
}

/** Junction row of a heatsinked part: a scenario in which it could not be computed comes first, then the hottest. */
export function junctionTemp(rows: SinkRow[], ref: string): SinkRow | null {
  const rank = (r: SinkRow) => r.t_junction ?? Infinity;
  return rows.filter((r) => r.ref === ref).sort((a, b) => rank(b) - rank(a))[0] || null;
}
