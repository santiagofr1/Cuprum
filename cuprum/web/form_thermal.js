// What the last run found out about temperatures (thermal.map and thermal.junction data), for the Parts and Environment tabs.
export async function lastResults() {
  try {
    const r = await fetch("/api/results/latest");
    return r.ok ? await r.json() : null;
  } catch (e) {
    return null;
  }
}

const dataOf = (results, id) => results?.checks.find((c) => c.id === id)?.data;

// the scenarios of the board heat map, null without any
export function thermalScenarios(results) {
  const sc = dataOf(results, "thermal.map")?.scenarios;
  return sc && Object.keys(sc).length ? sc : null;
}

export async function lastThermal() {
  return thermalScenarios(await lastResults());
}

// the heatsinked parts of the junction check, one row per part and scenario
export function sinkRows(results) {
  return (dataOf(results, "thermal.junction")?.rows || []).filter((r) => r.kind === "sink");
}

// board temperature under a part: the hottest over the scenarios, with the scenario it comes from
export function boardTemp(scenarios, ref) {
  let best = null;
  for (const [name, s] of Object.entries(scenarios || {})) {
    const p = s.parts && s.parts[ref];
    if (p && (!best || p.t_board > best.t)) best = { t: p.t_board, scenario: name };
  }
  return best;
}

// junction row of a heatsinked part: a scenario in which it could not be computed comes first, then the hottest
export function junctionTemp(rows, ref) {
  const rank = (r) => r.t_junction ?? Infinity;
  return rows.filter((r) => r.ref === ref).sort((a, b) => rank(b) - rank(a))[0] || null;
}
