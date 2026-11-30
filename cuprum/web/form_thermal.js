// What the last run found out about temperatures (thermal.map data), for the Parts and Environment tabs.
export async function lastThermal() {
  try {
    const r = await fetch("/api/results/latest");
    if (!r.ok) return null;
    const row = (await r.json()).checks.find((c) => c.id === "thermal.map");
    return row && row.data && row.data.scenarios && Object.keys(row.data.scenarios).length ? row.data.scenarios : null;
  } catch (e) {
    return null;
  }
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
