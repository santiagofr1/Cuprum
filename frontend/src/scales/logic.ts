// How a map is coloured: what the person chose, what that gives with the range of the map and what to ask the server
// for. The server works it out the same way (results.drawn_scale, checks/maps.py).
import type { components } from "../api/schema";
import { sharedScale } from "../board/split";

type ColorBar = components["schemas"]["ColorBar"];
type Overlay = components["schemas"]["Overlay"];

export type Palette = "default" | "inferno" | "viridis" | "cividis";

/** What the person chose for one map; a key left out is automatic. */
export interface Choice {
  min?: number;
  max?: number;
  log?: boolean;
  palette?: Palette;
  hide?: boolean;
}

/** The colour scale of one map as the API takes it. */
export interface Look {
  min?: number;
  max?: number;
  scale?: "lin" | "log";
  palette?: Palette;
  outside?: "clip" | "hide";
}

export const PALETTE_NAMES: Palette[] = ["default", "inferno", "viridis", "cividis"];
export const LOG_DECADES = 1000;

const sampled = (colours: string): [number, string][] => colours.split(" ").map((c, i) => [i / 8, `#${c}`]);

/** The same stops as cuprum/checks/maps.py (tests/test_map_scales.py compares them). */
export const PALETTES: Record<Exclude<Palette, "default">, [number, string][]> = {
  inferno: sampled("000004 210c4a 57106e 8a226a bc3754 e45a31 f98e09 f9cb35 fcffa4"),
  viridis: sampled("440154 472d7b 3b528b 2c728e 21918c 28ae80 5ec962 addc30 fde725"),
  cividis: sampled("00224e 1a386f 434e6c 61656f 7d7c78 9b9476 bcae6c dec958 fee838"),
};

export const isAuto = (c: Choice): boolean =>
  c.min === undefined && c.max === undefined && !c.log && !c.hide && (c.palette ?? "default") === "default";

export interface Drawn {
  /** The colour bar as drawn: its ends and stops. */
  bar: ColorBar;
  log: boolean;
  hide: boolean;
  /** Why something chosen is not applied, "" when all is. */
  problem: string;
}

export const PROBLEMS = {
  order: "The minimum must be below the maximum: the automatic range is shown.",
  logRange: "A log scale needs values above zero: a linear one is shown.",
  logMin: "A log scale needs a minimum above zero: it starts three decades under the maximum.",
};

/** A map with the automatic colour bar `auto` under a choice. */
export function drawn(auto: ColorBar, choice: Choice): Drawn {
  let min = choice.min ?? auto.min, max = choice.max ?? auto.max, problem = "";
  if ((choice.min !== undefined || choice.max !== undefined) && !(min < max)) {
    [min, max, problem] = [auto.min, auto.max, PROBLEMS.order];
  }
  let log = !!choice.log;
  // the map itself must have something above zero: with a maximum typed over one that does not, all of it would be out
  if (log && !(max > 0 && auto.max > 0)) [log, problem] = [false, problem || PROBLEMS.logRange];
  if (log && min <= 0) {
    if (choice.min !== undefined) problem = PROBLEMS.logMin;
    min = max / LOG_DECADES;
  }
  const palette = choice.palette ?? "default";
  const stops = palette === "default" ? auto.stops : PALETTES[palette];
  return { bar: { ...auto, min, max, stops }, log, hide: !!choice.hide, problem };
}

/** What to ask the server for. The ends go always: the server must not work out others. */
export function look(d: Drawn, choice: Choice): Look {
  return {
    min: d.bar.min,
    max: d.bar.max,
    ...(d.log ? { scale: "log" as const } : {}),
    ...(choice.palette && choice.palette !== "default" ? { palette: choice.palette } : {}),
    ...(d.hide ? { outside: "hide" as const } : {}),
  };
}

/** The value in the middle of the bar. */
export const middle = (bar: ColorBar, log: boolean): number =>
  log ? Math.sqrt(bar.min * bar.max) : (bar.min + bar.max) / 2;

/** One colour bar of the legend, with the maps it speaks for. */
export interface Bar extends Drawn {
  ids: string[];
  auto: ColorBar;
  choice: Choice;
  /** The run kept the values: the scale can be changed. */
  adjustable: boolean;
}

export interface Pair {
  shared: boolean;
  /** The bar of each view; the same object twice when they share it. */
  bars: (Bar | null)[];
  /** How to colour the picture of each view; null shows the stored one. */
  looks: (Look | null)[];
}

/** The scales of the maps of the views (one, or two in a split view). Two maps of one quantity share theirs. */
export function views(maps: (Overlay | null | undefined)[], choices: Record<string, Choice>): Pair {
  const [a, b] = maps;
  const union = a?.values && b?.values ? sharedScale(a, b) : null;
  const bar = (map: Overlay, others: Overlay[], range: { min: number; max: number } | null): Bar => {
    const auto = { ...map.colorbar!, ...range };
    const adjustable = map.values === true && map.kind === "image";
    const ids = [...new Set([map.id, ...others.map((o) => o.id)])];
    // shared: what was chosen for the first map, else for the second
    const choice = adjustable ? (ids.map((id) => choices[id]).find(Boolean) ?? {}) : {};
    return { ids, auto, choice, adjustable, ...drawn(auto, choice) };
  };
  const one = union ? bar(a!, [b!], union) : null;
  const bars = maps.map((map) => (one ?? (map?.colorbar ? bar(map, [], null) : null)));
  return {
    shared: !!one,
    bars,
    looks: bars.map((x) => (x && x.adjustable && (one || !isAuto(x.choice)) ? look(x, x.choice) : null)),
  };
}

/** The `scales` of GET /api/report: what was chosen for the maps of the run; "" when nothing was. */
export function reportScales(maps: Overlay[], choices: Record<string, Choice>): string {
  const out: Record<string, Look> = {};
  for (const map of maps) {
    const choice = choices[map.id];
    if (!choice || isAuto(choice) || !map.colorbar || !map.values) continue;
    const d = drawn(map.colorbar, choice);
    out[map.id] = look(d, choice);
  }
  return Object.keys(out).length ? JSON.stringify(out) : "";
}
