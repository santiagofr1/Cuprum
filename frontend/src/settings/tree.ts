// The blocks of the power tree and what each of their fields shows, without DOM.
import { getPath, TREE_REQUIRED, type Draft, type Group, type Settings, type State, type Table } from "./draft";
import type { Kind } from "./treeLayout";

export const GROUP: Record<Kind, Group> = { source: "sources", regulator: "regulators", load: "loads", link: "links" };
export const TABLE = {
  sources: "TomlSourceSettings", regulators: "TomlRegulatorSettings", loads: "TomlLoadSettings", links: "TomlLinkSettings",
} as const;

export type Tree = Settings["tree"];
export type Inferred = Settings["regulators"][number];

/** A block as the server computed it (power_tree.py). */
export interface Computed {
  id: string;
  kind: Kind;
  name: string;
  label: string;
  net: string;
  volts: number | null;
  parent: string | null;
  amps: Record<string, number | null>;
  amps_out: Record<string, number | null>;
  watts: Record<string, number | null>;
  source: string;
  why: string;
}

export interface TreeNode {
  id: string;
  kind: Kind;
  name: string;
  parent: string | null;
  lines: string[]; // the values: two lines per scenario
  source: string;
  why: string;
  note: string; // why it is drawn dashed; "" for a block of the tree
}

const STRINGS = {
  inferredOut: "inferred, not in the tree",
  off: "removed",
  incomplete: "incomplete",
  notIn: "not in the tree",
};

const num = (v: number | null | undefined, unit: string) =>
  v === null || v === undefined ? `? ${unit}` : `${+v.toPrecision(3)} ${unit}`;

function lines(n: Computed): string[] {
  const scenarios = Object.keys(n.amps);
  return scenarios.flatMap((s) => {
    const amps = n.kind === "regulator" ? `in ${num(n.amps[s], "A")} · out ${num(n.amps_out[s], "A")}`
      : n.kind === "source" ? `out ${num(n.amps[s], "A")}` : num(n.amps[s], "A");
    const prefix = scenarios.length > 1 ? `${s}: ` : ""; // two short lines, so that they do not wrap in a block
    return [`${prefix}${num(n.volts, "V")} · ${num(n.watts[s], "W")}`, amps];
  });
}

const marked = (t: Table | undefined) => !!t?.proposed?.length;

/** The computed blocks, the declared entries they lack and the inferred regulators that are not in the tree. */
export function treeNodes(draft: Draft, tree: Tree | null, inferred: Inferred[]): TreeNode[] {
  const out: TreeNode[] = [];
  for (const n of (tree?.nodes ?? []) as unknown as Computed[]) {
    const table = draft[GROUP[n.kind]][n.name];
    // an answer that is older than the draft: what was removed since
    if (!table && (n.kind === "source" || n.kind === "load")) continue;
    if (table?.enabled === false) continue;
    out.push({ id: n.id, kind: n.kind, name: n.name, parent: n.parent, lines: lines(n),
      source: marked(table) ? "proposed" : n.source, why: n.why, note: "" });
  }
  const ids = new Set(out.map((n) => n.id));
  for (const kind of Object.keys(GROUP) as Kind[]) {
    for (const [name, table] of Object.entries(draft[GROUP[kind]])) {
      const id = `${kind}:${name}`;
      if (ids.has(id)) continue;
      ids.add(id);
      const missing = (TREE_REQUIRED[GROUP[kind]] ?? []).filter((k) => table[k] === undefined);
      out.push({ id, kind, name, parent: null, lines: [], source: marked(table) ? "proposed" : "declared", why: "",
        note: table.enabled === false ? STRINGS.off : missing.length ? STRINGS.incomplete : STRINGS.notIn });
    }
  }
  for (const r of inferred) {
    const id = `regulator:${r.ref}`;
    if (ids.has(id)) continue;
    out.push({ id, kind: "regulator", name: r.ref, parent: null, lines: [num(r.vout.value, "V")], source: "inferred",
      why: r.vout.why, note: STRINGS.inferredOut });
  }
  return out;
}

const computed = (tree: Tree | null, id: string) =>
  (tree?.nodes as unknown as Computed[] | undefined)?.find((n) => n.id === id);

/** What a field of a block shows while the draft does not give it, and its placeholder. */
export function fieldState(kind: Kind, name: string, key: string, draft: Draft, tree: Tree | null,
  inferred: Inferred[]): { state: State; placeholder: string } {
  const found = kind === "regulator" ? inferred.find((r) => r.ref === name) : undefined;
  const node = computed(tree, `${kind}:${name}`);
  const table = draft[GROUP[kind]][name];
  const given = (value: unknown, source: string, why: string) => ({ state: { value, source, why }, placeholder: "—" });
  const fallback = (placeholder: string, why: string) => ({ state: { value: null, source: "default", why, keep: true }, placeholder });
  if ((TREE_REQUIRED[GROUP[kind]] ?? []).includes(key)) return given(null, "missing", "needed to compute the tree");
  if (kind === "regulator") {
    const type = (table?.type as string | undefined) ?? found?.type;
    if (key === "type" && found) return given(found.type, "inferred", "from the part");
    if (key === "volts") {
      if (found?.vout.value !== null && found?.vout.value !== undefined && type !== "isolated") {
        return given(found.vout.value, "inferred", found.vout.why);
      }
      if (node?.volts !== null && node?.volts !== undefined) return given(node.volts, "inferred", node.why);
    }
    if (key === "efficiency" && type && type !== "linear") return fallback("0.85", "0.85 when not given");
    if (key === "quiescent_a" && type === "linear") return fallback("0", "0 when not given");
    if (key === "accuracy_pct") return fallback("0", "0 when not given");
    if (["input", "output", "ground"].includes(key) && found) {
      return { state: { value: null, source: "inferred", why: "taken from the schematic when not given", keep: true }, placeholder: "—" };
    }
    if (["type", "input", "output", "volts"].includes(key)) return given(null, "missing", "nothing says it");
  }
  if (kind === "source" && key === "accuracy_pct") return fallback("0", "0 when not given");
  if (kind === "link") return fallback("—", "taken from the schematic when not given");
  return fallback("—", "optional: not given");
}

/** The fields a block still needs for the tree to be computed. */
export function needed(kind: Kind, name: string, draft: Draft, tree: Tree | null, inferred: Inferred[]): string[] {
  const table: Table = draft[GROUP[kind]][name] ?? {};
  if (kind === "source" || kind === "load") return (TREE_REQUIRED[GROUP[kind]] ?? []).filter((k) => table[k] === undefined);
  if (kind === "link") {
    return "a" in table === "b" in table ? [] : ["a" in table ? "b" : "a"];
  }
  const out: string[] = [];
  const found = inferred.find((r) => r.ref === name);
  const node = computed(tree, `regulator:${name}`);
  const asked = (key: string) => !!tree?.problems.some((p) => p.includes(`declare \`${key}\` in [regulators.${name}]`));
  if (!found && table.type === undefined) out.push("type");
  for (const key of ["input", "output"]) if (table[key] === undefined && asked(key)) out.push(key);
  const volts = node ? node.volts : found?.vout.value;
  if (table.volts === undefined && (volts === null || volts === undefined)) out.push("volts");
  return out;
}

/** The pads a block names, with the colour of their ring. */
export function blockPads(draft: Draft, kind: Kind, name: string): { pad: string; severity: "in" | "out" }[] {
  const keys: [string, "in" | "out"][] = [["supply", "in"], ["input", "in"], ["output", "in"], ["a", "in"], ["sense", "in"],
    ["ground", "out"], ["output_ground", "out"], ["b", "out"], ["sense_ground", "out"]];
  return keys.flatMap(([key, severity]) =>
    ((getPath(draft, [GROUP[kind], name, key]) as string[] | undefined) ?? []).map((pad) => ({ pad, severity })));
}
