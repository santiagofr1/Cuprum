// The spreadsheet tables of Setup, without DOM: selection, tab-separated text, what a cell accepts, sort and filter.
import type { Path, State } from "./draft";
import type { Spec } from "./schema";

export interface Pos {
  r: number;
  c: number;
}

/** A rectangle from the cell where it started (anchor) to the active one (focus). */
export interface Selection {
  anchor: Pos;
  focus: Pos;
}

export type CellType =
  | ({ kind: "number" } & Pick<Spec, "minimum" | "maximum" | "exclusiveMinimum">)
  | { kind: "enum"; options: string[]; labels: Record<string, string> }
  | { kind: "boolean" }
  | { kind: "text" }
  /** Pads as REF.NUM, all of one net; `netOf` gives undefined for a pad the board does not have. */
  | { kind: "pads"; netOf: (id: string) => string | undefined }
  /** A current: one number, or one per scenario. */
  | { kind: "amps" };

export interface EditCell {
  type: CellType;
  path: Path;
  state: State;
  errorPath: string;
  help?: string;
  onchange?: () => void;
}

export interface TextCell {
  text: string;
  title?: string;
  sort?: number | string | null;
}

export type Cell = EditCell | TextCell;
export const editable = (cell: Cell): cell is EditCell => "path" in cell;

// ---- selection ----
const limit = (v: number, n: number) => Math.max(0, Math.min(v, n - 1));
export const clampPos = (p: Pos, rows: number, cols: number): Pos => ({ r: limit(p.r, rows), c: limit(p.c, cols) });

export const single = (p: Pos): Selection => ({ anchor: p, focus: p });

export function move(sel: Selection, dr: number, dc: number, extend: boolean, rows: number, cols: number): Selection {
  const focus = clampPos({ r: sel.focus.r + dr, c: sel.focus.c + dc }, rows, cols);
  return { anchor: extend ? sel.anchor : focus, focus };
}

/** The cell after `p` (before it, going back), along the rows; null past either end. */
export function tabTo(p: Pos, back: boolean, rows: number, cols: number): Pos | null {
  const i = p.r * cols + p.c + (back ? -1 : 1);
  return i < 0 || i >= rows * cols ? null : { r: Math.floor(i / cols), c: i % cols };
}

export function bounds({ anchor, focus }: Selection) {
  return {
    r0: Math.min(anchor.r, focus.r), r1: Math.max(anchor.r, focus.r),
    c0: Math.min(anchor.c, focus.c), c1: Math.max(anchor.c, focus.c),
  };
}

export function inside(sel: Selection, r: number, c: number): boolean {
  const b = bounds(sel);
  return r >= b.r0 && r <= b.r1 && c >= b.c0 && c <= b.c1;
}

// ---- tab-separated values, as Excel and LibreOffice write them ----
export function parseTsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [], field = "", i = 0;
  const end = () => {
    row.push(field);
    field = "";
  };
  while (i < text.length) {
    const ch = text[i];
    // a quoted field: tabs and line breaks are its own, "" is a quote
    const quoted = ch === '"' && field === "" ? /^"((?:[^"]|"")*)"(?=[\t\r\n]|$)/.exec(text.slice(i)) : null;
    if (quoted) {
      field = quoted[1].replaceAll('""', '"');
      i += quoted[0].length;
      continue;
    }
    if (ch === "\t") end();
    else if (ch === "\n" || ch === "\r") {
      end();
      rows.push(row);
      row = [];
      if (ch === "\r" && text[i + 1] === "\n") i++;
    } else field += ch;
    i++;
  }
  if (field !== "" || row.length) {
    end();
    rows.push(row);
  }
  return rows;
}

export const toTsv = (rows: string[][]): string =>
  rows.map((row) => row.map((v) => (/[\t\r\n"]/.test(v) ? `"${v.replaceAll('"', '""')}"` : v)).join("\t")).join("\n");

/** Where a pasted block goes: from the top left of the selection; one value fills the whole of it. */
export function pasteTargets(clip: string[][], sel: Selection, rows: number, cols: number) {
  const b = bounds(sel);
  const one = clip.length === 1 && clip[0].length === 1;
  const block = one ? Array.from({ length: b.r1 - b.r0 + 1 }, () => Array<string>(b.c1 - b.c0 + 1).fill(clip[0][0])) : clip;
  const cells: (Pos & { text: string })[] = [];
  let outside = 0;
  block.forEach((line, i) => line.forEach((text, j) => {
    const r = b.r0 + i, c = b.c0 + j;
    if (r < rows && c < cols) cells.push({ r, c, text });
    else outside++;
  }));
  return { cells, outside };
}

// ---- values ----
export type Coerced = { value: unknown } | { error: string };

const NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;
const TRUE = ["true", "yes", "1", "on"];
const FALSE = ["false", "no", "0", "off"];

function number(text: string, limits: Pick<Spec, "minimum" | "maximum" | "exclusiveMinimum">): Coerced {
  if (!NUMBER.test(text)) {
    return { error: text.includes(",") ? `'${text}': use '.' as the decimal separator` : `'${text}' is not a number` };
  }
  const value = Number(text), { minimum, maximum, exclusiveMinimum } = limits;
  if (!Number.isFinite(value)) return { error: `'${text}' is not a number` };
  if (minimum !== undefined && value < minimum) return { error: `${text} is below the minimum, ${minimum}` };
  if (exclusiveMinimum !== undefined && value <= exclusiveMinimum) return { error: `${text} must be above ${exclusiveMinimum}` };
  if (maximum !== undefined && value > maximum) return { error: `${text} is above the maximum, ${maximum}` };
  return { value };
}

function pads(text: string, netOf: (id: string) => string | undefined): Coerced {
  const ids = [...new Set(text.split(/[\s,;]+/).filter(Boolean))];
  for (const id of ids) {
    if (netOf(id) === undefined) return { error: `there is no pad ${id} on the board` };
    if (netOf(id) !== netOf(ids[0])) return { error: `pad ${id} is on net "${netOf(id)}", not "${netOf(ids[0])}"` };
  }
  return { value: ids };
}

function amps(text: string): Coerced {
  if (!text.includes("=")) return number(text, { minimum: 0 });
  const value: Record<string, number> = {};
  for (const part of text.split(/;|(?<==\s*[^\s=;]+)\s+/).map((p) => p.trim()).filter(Boolean)) {
    const at = part.lastIndexOf("=");
    const name = part.slice(0, at).trim();
    if (at < 0 || !name) return { error: `'${part}': write one current per scenario as name=amps; name=amps` };
    const n = number(part.slice(at + 1).trim(), { minimum: 0 });
    if ("error" in n) return n;
    value[name] = n.value as number;
  }
  return { value };
}

/** A typed or pasted text as the value of a cell; {value: undefined} for an empty one (the file will not say it). */
export function coerce(text: string, type: CellType): Coerced {
  const t = text.trim();
  if (t === "") return { value: undefined };
  switch (type.kind) {
    case "number": return number(t, type);
    case "boolean": {
      const low = t.toLowerCase();
      if (TRUE.includes(low)) return { value: true };
      return FALSE.includes(low) ? { value: false } : { error: `'${t}' is not true or false` };
    }
    case "enum": {
      const low = t.toLowerCase();
      const found = type.options.find((o) => o.toLowerCase() === low || type.labels[o]?.toLowerCase() === low);
      return found === undefined ? { error: `'${t}' is not one of ${type.options.join(", ")}` } : { value: found };
    }
    case "pads": return pads(t, type.netOf);
    case "amps": return amps(t);
    default: return { value: t };
  }
}

/** The text of a value, which `coerce` reads back. */
export function format(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.join(" ");
  if (typeof value === "object") return Object.entries(value).map(([k, v]) => `${k}=${v}`).join("; ");
  return String(value);
}

// ---- sort and filter ----
export interface Sort {
  key: string;
  dir: 1 | -1;
}

/** Ascending, descending, then as they came. */
export const nextSort = (sort: Sort | null, key: string): Sort | null =>
  sort?.key !== key ? { key, dir: 1 } : sort.dir === 1 ? { key, dir: -1 } : null;

/** Numbers by value, text in natural order; rows without a value are last in both directions. */
export function sortRows<T>(rows: T[], value: (row: T) => unknown, dir: 1 | -1): T[] {
  const empty = (v: unknown) => v === null || v === undefined || v === "";
  return [...rows].sort((a, b) => {
    const x = value(a), y = value(b);
    if (empty(x) || empty(y)) return Number(empty(x)) - Number(empty(y));
    if (typeof x === "number" && typeof y === "number") return dir * (x - y);
    return dir * format(x).localeCompare(format(y), undefined, { numeric: true });
  });
}

/** The rows whose text contains what each column filter asks for, without regard to case. */
export function filterRows<T>(rows: T[], filters: Record<string, string>, text: (row: T, key: string) => string): T[] {
  const wanted = Object.entries(filters).map(([k, v]) => [k, v.trim().toLowerCase()]).filter(([, v]) => v);
  return rows.filter((row) => wanted.every(([key, v]) => text(row, key).toLowerCase().includes(v)));
}
