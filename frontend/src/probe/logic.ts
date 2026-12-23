// What the probes read, side by side: one table per quantity and case, each pin against pin 1.
import type { components } from "../api/schema";

export type ProbeValue = components["schemas"]["ProbeValue"];

export interface Pin {
  n: number;
  x: number;
  y: number;
  layer: string;
  net: string | null;
  values: ProbeValue[];
  error: string;
  /** The server has not answered yet. */
  reading?: boolean;
}

export const KINDS: Record<string, string> = {
  potential: "Voltage",
  density: "Current density",
  temperature: "Temperature",
  selfheat: "Copper self-heating",
};

export interface PinRow {
  n: number;
  /** null: no copper of the map at the pin. */
  value: number | null;
  /** From pin 1; null for pin 1 and when either has no value. */
  delta: number | null;
  /** False: the run kept no values of the map. */
  stored: boolean;
  reading: boolean;
}

export interface Quantity {
  kind: string;
  title: string;
  label: string;
  unit: string;
  case: string;
  rows: PinRow[];
}

/** Board point to probe layer: that of the map looked at, else the copper clicked, else the side in front. */
export function probeLayer(mapLayer: string | undefined, clicked: string | undefined, layers: readonly string[],
  visible: Readonly<Record<string, boolean>>, flipped: boolean): string {
  if (mapLayer) return mapLayer;
  if (clicked) return clicked;
  const order = flipped ? [...layers].reverse() : [...layers];
  return order.find((l) => visible[l]) ?? order[0] ?? "";
}

/**
 * One table per kind of map. All pins are read from the same case, so that their differences mean something: `wanted`
 * (the case of the map on the board) when the kind has it, else the first one with a value at some pin.
 */
export function quantities(pins: Pin[], wanted: string | undefined): Quantity[] {
  const all = pins.flatMap((p) => p.values);
  return Object.entries(KINDS).flatMap(([kind, title]): Quantity[] => {
    const of = all.filter((v) => v.kind === kind);
    if (!of.length) return [];
    const name = (of.find((v) => v.case === wanted) ?? of.find((v) => v.value !== null) ?? of[0]).case;
    const read = pins.map((p) => p.values.find((v) => v.kind === kind && v.case === name));
    const first = read[0]?.value ?? null;
    const known = of.find((v) => v.case === name)!;
    return [{
      kind, title, label: known.label, unit: known.unit, case: name,
      rows: pins.map((p, i): PinRow => {
        const value = read[i]?.value ?? null;
        return {
          n: p.n, value, stored: read[i]?.stored ?? true, reading: !!p.reading,
          delta: i && value !== null && first !== null ? value - first : null,
        };
      }),
    }];
  });
}

/** The kinds with no map at any pin: the run does not have them. */
export const missingKinds = (pins: Pin[]): string[] => {
  const found = new Set(pins.flatMap((p) => p.values.map((v) => v.kind)));
  return Object.keys(KINDS).filter((k) => !found.has(k)).map((k) => KINDS[k]);
};

/** A value with four figures and its unit. */
export const reading = (v: number, unit: string): string => `${+v.toPrecision(4)}${unit ? ` ${unit}` : ""}`;
