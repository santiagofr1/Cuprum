import { describe, expect, it } from "vitest";
import {
  bounds, coerce, filterRows, format, inside, move, nextSort, parseTsv, pasteTargets, single, sortRows, tabTo, toTsv,
} from "../src/settings/grid";

describe("selection", () => {
  it("moves and extends inside the table", () => {
    const at = single({ r: 0, c: 0 });
    expect(move(at, -1, -1, false, 3, 3)).toEqual(at);
    const sel = move(move(at, 1, 0, true, 3, 3), 0, 5, true, 3, 3);
    expect(sel).toEqual({ anchor: { r: 0, c: 0 }, focus: { r: 1, c: 2 } });
    expect(bounds({ anchor: sel.focus, focus: sel.anchor })).toEqual({ r0: 0, r1: 1, c0: 0, c1: 2 });
    expect(inside(sel, 1, 1)).toBe(true);
    expect(inside(sel, 2, 1)).toBe(false);
  });
  it("tabs along the rows and leaves at the ends", () => {
    expect(tabTo({ r: 0, c: 2 }, false, 2, 3)).toEqual({ r: 1, c: 0 });
    expect(tabTo({ r: 1, c: 0 }, true, 2, 3)).toEqual({ r: 0, c: 2 });
    expect(tabTo({ r: 1, c: 2 }, false, 2, 3)).toBeNull();
    expect(tabTo({ r: 0, c: 0 }, true, 2, 3)).toBeNull();
  });
});

describe("tab-separated text", () => {
  it("reads what spreadsheets write", () => {
    expect(parseTsv("a\tb\r\nc\td\r\n")).toEqual([["a", "b"], ["c", "d"]]);
    expect(parseTsv("1\t\t\n")).toEqual([["1", "", ""]]);
    expect(parseTsv('"two\nlines"\t"a ""b"""\n3')).toEqual([["two\nlines", 'a "b"'], ["3"]]);
    expect(parseTsv('5" pipe\tx')).toEqual([['5" pipe', "x"]]);
    expect(parseTsv("")).toEqual([]);
  });
  it("writes what it reads back", () => {
    const rows = [["a", "1.5", ""], ['say "x"', "tab\there", "line\nbreak"]];
    expect(parseTsv(toTsv(rows))).toEqual(rows);
    expect(toTsv([["power", "12"]])).toBe("power\t12");
  });
  it("places a block from the top left of the selection, and one value in all of it", () => {
    const sel = { anchor: { r: 1, c: 2 }, focus: { r: 0, c: 1 } };
    expect(pasteTargets([["7"]], sel, 3, 3).cells.map((c) => [c.r, c.c, c.text]))
      .toEqual([[0, 1, "7"], [0, 2, "7"], [1, 1, "7"], [1, 2, "7"]]);
    const over = pasteTargets([["a", "b", "c"], ["d"]], single({ r: 2, c: 1 }), 3, 3);
    expect(over.cells.map((c) => c.text)).toEqual(["a", "b"]);
    expect(over.outside).toBe(2);
  });
});

describe("what a cell accepts", () => {
  const num = { kind: "number", minimum: 0, maximum: 10 } as const;
  it("takes numbers with '.' only, inside the limits of the schema", () => {
    expect(coerce(" 1.5 ", num)).toEqual({ value: 1.5 });
    expect(coerce("1e1", num)).toEqual({ value: 10 });
    expect(coerce("", num)).toEqual({ value: undefined });
    expect(coerce("1,5", num)).toEqual({ error: "'1,5': use '.' as the decimal separator" });
    for (const bad of ["x", "-", "0x10", "Infinity", "1e999", "-1", "11"]) expect(coerce(bad, num)).toHaveProperty("error");
    expect(coerce("0", { kind: "number", exclusiveMinimum: 0 })).toHaveProperty("error");
    expect(coerce("-40", { kind: "number" })).toEqual({ value: -40 });
  });
  it("takes choices by value or label, and booleans as spreadsheets write them", () => {
    const kind = { kind: "enum", options: ["power", "highspeed"], labels: { highspeed: "high speed" } } as const;
    const type = { ...kind, options: [...kind.options] };
    expect(coerce("High Speed", type)).toEqual({ value: "highspeed" });
    expect(coerce("POWER", type)).toEqual({ value: "power" });
    expect(coerce("mains", type)).toHaveProperty("error");
    expect(coerce("TRUE", { kind: "boolean" })).toEqual({ value: true });
    expect(coerce("no", { kind: "boolean" })).toEqual({ value: false });
    expect(coerce("maybe", { kind: "boolean" })).toHaveProperty("error");
  });
  it("takes pads of one net", () => {
    const nets: Record<string, string> = { "J1.1": "+12V", "J1.2": "+12V", "J1.3": "GND" };
    const pads = { kind: "pads", netOf: (id: string) => nets[id] } as const;
    expect(coerce("J1.1, J1.2 J1.1", pads)).toEqual({ value: ["J1.1", "J1.2"] });
    expect(coerce("J9.1", pads)).toEqual({ error: "there is no pad J9.1 on the board" });
    expect(coerce("J1.1 J1.3", pads)).toHaveProperty("error");
  });
  it("takes one current or one per scenario", () => {
    const amps = { kind: "amps" } as const;
    expect(coerce("2.5", amps)).toEqual({ value: 2.5 });
    expect(coerce("idle=0.5; full load=2", amps)).toEqual({ value: { idle: 0.5, "full load": 2 } });
    expect(coerce("idle=0.5 stall=3", amps)).toEqual({ value: { idle: 0.5, stall: 3 } });
    expect(coerce("idle=0,5", amps)).toEqual({ error: "'0,5': use '.' as the decimal separator" });
    expect(coerce("2,5", amps)).toHaveProperty("error");
    expect(coerce("-1", amps)).toHaveProperty("error");
    expect(format({ idle: 0.5, stall: 3 })).toBe("idle=0.5; stall=3");
    expect(format(["J1.1", "J1.2"])).toBe("J1.1 J1.2");
    expect(format(null)).toBe("");
  });
});

describe("sort and filter", () => {
  it("cycles a column", () => {
    const up = nextSort(null, "a");
    expect(up).toEqual({ key: "a", dir: 1 });
    expect(nextSort(up, "a")).toEqual({ key: "a", dir: -1 });
    expect(nextSort(nextSort(up, "a"), "a")).toBeNull();
    expect(nextSort(up, "b")).toEqual({ key: "b", dir: 1 });
  });
  it("sorts numbers and names, the empty ones last", () => {
    const by: Record<string, unknown> = { R10: 2, R2: 10, R1: null };
    const ids = Object.keys(by);
    expect(sortRows(ids, (id) => by[id], 1)).toEqual(["R10", "R2", "R1"]);
    expect(sortRows(ids, (id) => by[id], -1)).toEqual(["R2", "R10", "R1"]);
    expect(sortRows(ids, (id) => id, 1)).toEqual(["R1", "R2", "R10"]);
  });
  it("filters by every column that asks", () => {
    const text = (row: string[], key: string) => row[Number(key)];
    const rows = [["+12V", "power"], ["GND", "ground"], ["+5V", "power"]];
    expect(filterRows(rows, { "0": "+", "1": "POW" }, text)).toEqual([rows[0], rows[2]]);
    expect(filterRows(rows, { "0": " " }, text)).toEqual(rows);
  });
});
