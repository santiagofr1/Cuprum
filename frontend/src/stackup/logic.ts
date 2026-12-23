// The Stackup tab without the DOM: the layers with the what-if of the draft over them, and the cross-section.
import type { components } from "../api/schema";

export type StackLayer = components["schemas"]["StackLayer"];

export interface WhatIf {
  copper_um?: Record<string, number>;
  dielectric_mm?: Record<string, number>;
}

export interface Layer extends StackLayer {
  /** What a run with the what-if would use instead of `thickness`; null when this layer is not changed. */
  tried: number | null;
}

export const withWhatIf = (layers: StackLayer[], whatIf: WhatIf): Layer[] =>
  layers.map((l) => ({ ...l, tried: (l.editable && whatIf[l.editable]?.[l.name]) ?? null }));

export const changedCount = (whatIf: WhatIf): number =>
  Object.keys(whatIf.copper_um ?? {}).length + Object.keys(whatIf.dielectric_mm ?? {}).length;

/** The what-if with one thickness set, or removed (null); empty tables are left out. */
export function setThickness(whatIf: WhatIf, table: keyof WhatIf, name: string, value: number | null): WhatIf {
  const values = { ...whatIf[table] };
  if (value === null) delete values[name];
  else values[name] = value;
  const out: WhatIf = { ...whatIf, [table]: values };
  if (!Object.keys(values).length) delete out[table];
  return out;
}

/** Copper is drawn this much thicker than the dielectrics, or it would not be seen. */
export const COPPER_SCALE = 5;
/** Height of a layer whose thickness nothing says. */
export const UNKNOWN_PX = 5;

export interface Drawn {
  layer: Layer;
  y: number;
  height: number;
  /** The thickness is known, so the height means something. */
  toScale: boolean;
}

const millimetres = (l: Layer): number | null => {
  const v = l.tried ?? l.thickness.value;
  return v === null || v === undefined ? null : l.unit === "mm" ? v : v / 1000;
};

/** The layers top to bottom in a drawing about `height` px high: heights proportional to the thickness, that of copper
 *  COPPER_SCALE times more. */
export function crossSection(layers: Layer[], height = 320): { items: Drawn[]; height: number } {
  const drawn = layers.map((l) => (millimetres(l) ?? 0) * (l.type === "copper" ? COPPER_SCALE : 1));
  const total = drawn.reduce((a, b) => a + b, 0);
  const scale = total > 0 ? height / total : 0;
  let y = 0;
  const items = layers.map((layer, i): Drawn => {
    const toScale = millimetres(layer) !== null;
    const h = toScale ? drawn[i] * scale : UNKNOWN_PX;
    const item = { layer, y, height: h, toScale };
    y += h;
    return item;
  });
  return { items, height: y };
}
