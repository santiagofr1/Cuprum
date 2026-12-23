import { describe, expect, it } from "vitest";
import { sharedScale, linkViews } from "../src/board/split";
import type { BoardDrawing } from "../src/board/drawing";
import type { ViewState } from "../src/board/types";
import { change, changeText, filtered, numbered, pickRuns, type ComparedFinding, type ComparedValue, type RunInfo } from "../src/compare/logic";
import { partnerMap, type GroupMap } from "../src/review/logic";

const finding = (id: string, state: ComparedFinding["state"], severity: ComparedFinding["severity"]) =>
  ({ id, state, severity } as ComparedFinding);

describe("compared findings", () => {
  const list = numbered([finding("s", "still", "error"), finding("f", "fixed", "warning"), finding("w", "new", "warning"),
    finding("e", "new", "error")]);

  it("are numbered new, fixed, still, errors first", () => {
    expect(list.map((x) => [x.n, x.finding.id])).toEqual([[1, "e"], [2, "w"], [3, "f"], [4, "s"]]);
  });

  it("keep their numbers when filtered", () => {
    expect(filtered(list, "fixed").map((x) => x.n)).toEqual([3]);
    expect(filtered(list, "all")).toHaveLength(4);
  });

  it("are said in words", () => {
    expect(changeText({ counts: { new: 2, fixed: 1, still: 3 }, not_compared: [] }))
      .toBe("2 new problems, 1 fixed, 3 still there.");
    expect(changeText({ counts: { new: 0, fixed: 0, still: 1 }, not_compared: ["a"] }))
      .toBe("No new problem, none fixed, 1 still there. 1 check not compared: not run in both.");
    expect(changeText({ counts: { new: 0, fixed: 0, still: 0 }, not_compared: [] })).toBe("No errors or warnings in either run.");
  });
});

describe("key values", () => {
  const value = (before: number | null, after: number | null, better: "lower" | "higher" = "lower") =>
    ({ kind: "drop", name: "A", unit: "mV", before, after, better }) as ComparedValue;

  it("say the direction and whether it is good", () => {
    expect(change(value(30, 45))).toEqual({ kind: "worse", text: "↑ +15 mV, worse" });
    expect(change(value(45, 30))).toEqual({ kind: "better", text: "↓ −15 mV, better" });
    expect(change(value(1, 2, "higher")).kind).toBe("better");
    expect(change(value(10.001, 10.002)).kind).toBe("same");
    expect(change(value(null, 2))).toEqual({ kind: "unknown", text: "only now" });
    expect(change(value(2, null)).text).toBe("only before");
  });
});

const map = (id: string, min: number, max: number, unit = "mV", kind = "image") =>
  ({ id, kind, case: id.split(":")[1], colorbar: { min, max, unit, label: id, stops: [[0, "#000000"]] } }) as unknown as GroupMap;

describe("the colour scale of two maps", () => {
  it("is the wider range of both", () => {
    const scale = sharedScale(map("potential:0:F.Cu", -5, 10), map("potential:0:B.Cu", -2, 30));
    expect(scale).toEqual({ min: -5, max: 30 });
    expect(scale).toEqual({ min: -5, max: 30 });
  });

  it("is not shared between quantities, drawings or a missing map", () => {
    expect(sharedScale(map("a:0:F.Cu", 0, 1), map("b:0:F.Cu", 0, 1, "°C"))).toBeNull();
    expect(sharedScale(map("a:0:F.Cu", 0, 1), map("b:0:F.Cu", 0, 1, "mV", "svg"))).toBeNull();
    expect(sharedScale(map("a:0:F.Cu", 0, 1), null)).toBeNull();
  });
});

describe("the second map", () => {
  const maps = [map("potential:0:F.Cu", 0, 1), map("temperature:x:F.Cu", 0, 1), map("potential:1:F.Cu", 0, 1),
    map("potential:0:B.Cu", 0, 1)];

  it("is the same quantity of the same case in another layer", () => {
    expect(partnerMap(maps[0], maps)?.id).toBe("potential:0:B.Cu");
    expect(partnerMap(maps[1], maps)?.id).toBe("potential:0:F.Cu");
    expect(partnerMap(maps[0], [maps[0]])?.id).toBe("potential:0:F.Cu");
    expect(partnerMap(null, maps)).toBeNull();
  });
});

describe("two linked views", () => {
  // a drawing as linkViews sees it: a move says so, taking another view does not
  class Fake extends EventTarget {
    s = 1;
    said = 0;
    constructor(public board: object | null) {
      super();
    }
    viewState = () => ({ view: { cx: 0, cy: 0, s: this.s } }) as ViewState;
    setView = (state: ViewState) => {
      this.s = state.view.s;
    };
    zoom(s: number) {
      this.s = s;
      this.said++;
      this.dispatchEvent(new CustomEvent("view"));
    }
  }
  const as = (f: Fake) => f as unknown as BoardDrawing;

  it("follow each other without a loop, once the second has its board", () => {
    const a = new Fake({}), b = new Fake(null);
    a.s = 4;
    const unlink = linkViews(as(a), as(b));
    b.zoom(9); // before its board: the first stays
    expect(a.s).toBe(4);
    b.board = {};
    b.dispatchEvent(new CustomEvent("board"));
    expect(b.s).toBe(4);
    a.zoom(7);
    expect([b.s, b.said]).toEqual([7, 1]);
    b.zoom(2);
    expect([a.s, a.said]).toEqual([2, 1]);
    unlink();
    a.zoom(3);
    expect(b.s).toBe(2);
  });
});

describe("the runs compared by default", () => {
  const run = (id: string, what_if?: boolean) =>
    ({ id, what_if: what_if ? { copper_um: {}, dielectric_mm: {}, changes: [] } : null }) as unknown as RunInfo;

  it("are of the board, the what-if ones only when chosen", () => {
    const runs = [run("4", true), run("3"), run("2", true), run("1")];
    expect(pickRuns(runs, null, null)).toEqual({ before: "1", after: "3" });
    expect(pickRuns(runs, "3", "4")).toEqual({ before: "3", after: "4" });
    expect(pickRuns(runs, null, "4")).toEqual({ before: "3", after: "4" });
    expect(pickRuns([run("1")], null, null)).toEqual({ before: "1", after: "1" });
  });
});
