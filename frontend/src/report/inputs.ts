// Every value the checks used, with where it came from: the appendix of the report and its counts by source.
interface Value {
  value: unknown;
  source: string;
  why?: string | null;
}

interface Injection {
  pad?: string | null;
  x?: number;
  y?: number;
  layer?: string;
  amps: number;
}

interface Case {
  name: string;
  net: string;
  scenario: string;
  injections: Injection[];
  proposed?: string[];
  source?: string;
  why?: string;
}

/** The merged inputs, as cuprum/inputs.py gives them: only what the report reads. */
export interface Config {
  environment: Record<string, Value>;
  corners?: Record<string, Value>;
  stackup: { layer: string; copper_um: Value }[];
  nets: { name: string; kind: Value; v_max: Value }[];
  regulators: { ref: string; type: string; vout: Value }[];
  parts: ({ ref: string; value: string } & Record<string, unknown>)[];
  heatsinks?: { name: string; parts: string[]; theta_sa: Value }[];
  currents: Case[];
  tree?: { cases?: Case[] };
}

export interface Input extends Value {
  group: string;
  name: string;
}

const amps = (i: Injection) => `${i.pad || `${i.x},${i.y} ${i.layer}`} ${+i.amps.toPrecision(4)} A`;

export function inputRows(config: Config): Input[] {
  const rows: Input[] = [];
  const add = (group: string, name: string, v: Value) =>
    rows.push({ group, name, value: v.value, source: v.source, why: v.why ?? "" });
  for (const [k, v] of Object.entries(config.environment)) add("Environment", k, v);
  for (const [k, v] of Object.entries(config.corners ?? {})) add("Worst case", k, v);
  for (const s of config.stackup) add("Stackup", `${s.layer} copper (µm)`, s.copper_um);
  for (const n of config.nets) {
    add("Nets", `${n.name} kind`, n.kind);
    add("Nets", `${n.name} v_max (V)`, n.v_max);
  }
  for (const r of config.regulators) add("Regulators", `${r.ref} (${r.type}) output (V)`, r.vout);
  const of = (p: Config["parts"][number], key: string) => p[key] as Value | undefined;
  for (const p of config.parts) {
    const keys = ["power_w", "heatsink", "theta_jb", "t_max_c", ...(of(p, "heatsink")?.value === true ? ["theta_jc", "theta_cs", "sink"] : [])];
    for (const k of keys) add("Parts", `${p.ref} ${p.value} ${k}`, of(p, k)!);
  }
  for (const s of (config.heatsinks ?? []).filter((x) => x.parts.length)) {
    add("Heatsinks", `${s.name} θsa (K/W; ${s.parts.join(", ")})`, s.theta_sa);
  }
  for (const p of config.parts) {
    for (const [key, name] of [["rated_volts", "rated volts"], ["rated_watts", "rated watts"]]) {
      const v = of(p, key);
      if (v && v.value !== null) add("Parts", `${p.ref} ${name}`, v);
    }
  }
  for (const c of config.currents) {
    add("Currents", `${c.name} on ${c.net} (${c.scenario})`, {
      value: c.injections.map(amps).join("; "), source: c.proposed?.includes("injections") ? "proposed" : "declared",
      why: "cuprum.toml",
    });
  }
  for (const c of config.tree?.cases ?? []) {
    add("Currents", `${c.name} on ${c.net} (${c.scenario})`,
      { value: c.injections.map(amps).join("; "), source: c.source!, why: c.why });
  }
  return rows;
}

export const showValue = (v: unknown): string =>
  v === null || v === undefined ? "-" : String(typeof v === "number" ? +v.toPrecision(4) : v);

export function bySource(rows: Input[]): [string, number][] {
  const counts = new Map<string, number>();
  for (const r of rows) counts.set(r.source, (counts.get(r.source) ?? 0) + 1);
  return [...counts];
}
