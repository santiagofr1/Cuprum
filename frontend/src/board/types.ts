import type { Board, Pad } from "../api/client";

export type { Board, Pad };
export type Footprint = Board["footprints"][number];
export type Box = [number, number, number, number]; // x0, y0, x1, y1 in mm

export interface Size {
  w: number;
  h: number;
}

/** Display-space centre (mm) and px per mm. */
export interface View {
  cx: number;
  cy: number;
  s: number;
}

export interface Visibility {
  pads: boolean;
  vias: boolean;
  footprints: boolean;
  references: boolean;
  overlays: boolean;
}

export type Severity = "fail" | "warn" | "info" | "pass" | "in" | "out";

/** An overlay is SVG markup or a picture placed over a box of the board. */
export type OverlayContent = string | { image: string; bbox: Box };

/** What a click on the board means to a tool or a picker. */
export interface ClickInfo {
  kind: "none" | "pad" | "copper";
  x: number;
  y: number;
  pad?: string;
  id?: string;
  net?: number;
  netName?: string;
  layer?: string;
}

/** What a finding points at. */
export interface Where {
  net?: string | null;
  x?: number | null;
  y?: number | null;
  refs?: string[] | null;
  sheet?: string | null;
}

export interface PadClick {
  pad: string;
  net: number;
  padData?: Pad;
}

export interface NetSelect {
  net: number | null;
}

/** A numbered marker: a square for an error, a triangle for a warning, a circle for a note. */
export interface Marker {
  id: string;
  n: number;
  x: number;
  y: number;
  severity: "error" | "warning" | "info";
  /** In a comparison of two runs: its colour, its word under it and, when fixed, a check mark. */
  state?: "new" | "fixed" | "still";
}

/** A numbered pin placed by a tool. */
export interface Pin {
  n: number;
  x: number;
  y: number;
}

/** What two views of one board share: where they look, from which side and what they show. */
export interface ViewState {
  view: View;
  flipped: boolean;
  visible: Visibility;
  layerVisible: Record<string, boolean>;
}

export interface BoardEvents {
  view: CustomEvent<ViewState>;
  "marker-click": CustomEvent<{ id: string }>;
  "pad-click": CustomEvent<PadClick>;
  "net-select": CustomEvent<NetSelect>;
  board: CustomEvent<null>;
  tool: CustomEvent<((info: ClickInfo) => void) | null>;
}
