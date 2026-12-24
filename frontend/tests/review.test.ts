import { describe, expect, it } from "vitest";
import {
  acceptedReason, allFilters, boardState, defaultMap, estimate, estimateText, filtered, findingText, groupLabel,
  groupStatus, groupSummary, mapsOf, numbered, place, rowsOf, runLabel, selectedIds, setupTab, step,
  type Finding, type PlannedCheck, type Row, type Run,
} from "../src/review/logic";
import { budgetLines, thermalParts, treeSections, viaTable } from "../src/review/tables";

const finding = (id: string, severity: Finding["severity"], more: Partial<Finding> = {}): Finding =>
  ({ id, severity, message: `${id} message`, where: {}, provenance: [], data: {}, ...more });
const row = (id: string, status: Row["status"], findings: Finding[] = []): Row =>
  ({ id, group: "Current", title: id, status, findings, overlays: [] });
const check = (id: string, more: Partial<PlannedCheck> = {}): PlannedCheck => ({
  id, group: "Current", title: id, needs: [], missing: [], has_fallback: false, selectable: true, selected: true,
  quick: true, last_elapsed_s: 1, objects: null, coverage: null, blocked: null, ...more,
});

describe("groups", () => {
  const rows = [row("a", "pass"), row("b", "warn", [finding("w", "warning")]),
    row("c", "fail", [finding("n", "info"), finding("e1", "error"), finding("e2", "error", { new: true })])];

  it("takes the worst status and says it in words", () => {
    expect(groupStatus(rows)).toBe("fail");
    expect(groupLabel(rows)).toBe("2 fail");
    expect(groupLabel([rows[0]])).toBe("Pass");
    expect(groupLabel([rows[1]])).toBe("1 warn");
    expect(groupStatus([row("x", "skipped"), row("y", "notrun")])).toBe("skipped");
    expect(groupStatus([row("x", "running"), row("y", "fail")])).toBe("running");
    expect(groupSummary("Current", rows)).toBe(
      "Current: 1 check failed, 1 with warnings, 1 passed. Most urgent: e1 message.");
  });

  it("numbers failed checks first, errors first in each", () => {
    expect(numbered(rows).map((x) => [x.n, x.finding.id])).toEqual([[1, "e1"], [2, "e2"], [3, "n"], [4, "w"]]);
  });

  it("gives a finding of an old run, without id, one to key the lists by", () => {
    const old = finding("", "error");
    const ids = numbered([row("a", "fail", [old, { ...old }])]).map((x) => x.finding.id);
    expect(new Set(ids).size).toBe(2);
    expect(ids.every(Boolean)).toBe(true);
  });

  it("filters without renumbering", () => {
    const list = numbered(rows);
    const filters = allFilters();
    filters.severity.info = false;
    expect(filtered(list, filters).map((x) => x.n)).toEqual([1, 2, 4]);
    expect(filtered(list, { ...allFilters(), newOnly: true }).map((x) => x.finding.id)).toEqual(["e2"]);
    const accepted = [{ id: "e1", reason: "ok" }];
    expect(filtered(list, { ...allFilters(), accepted: false }, accepted).map((x) => x.n)).toEqual([2, 3, 4]);
    expect(acceptedReason(finding("z", "info", { data: { accepted: "from the run" } }))).toBe("from the run");
  });

  it("steps around the list", () => {
    const list = numbered(rows);
    expect(step(list, null, 1)).toBe("e1");
    expect(step(list, null, -1)).toBe("w");
    expect(step(list, "w", 1)).toBe("e1");
    expect(step([], null, 1)).toBeNull();
  });

  it("keeps the checks of the plan that have no result", () => {
    expect(rowsOf([check("a"), check("z")], [row("a", "pass")]).map((r) => r.status)).toEqual(["pass", undefined]);
  });
});

describe("findings", () => {
  it("splits the first sentence off as the title", () => {
    expect(findingText("U1 is hot; 120 °C over 85 °C.")).toEqual({ title: "U1 is hot", body: "120 °C over 85 °C." });
    expect(findingText("Track of 0.2 mm. Widen it")).toEqual({ title: "Track of 0.2 mm", body: "Widen it" });
    expect(findingText("All of it")).toEqual({ title: "All of it", body: "" });
  });

  it("places a marker at its position or on its part", () => {
    const parts = [{ ref: "R1", bbox: [0, 0, 2, 4] }];
    expect(place(finding("a", "error", { where: { x: 1, y: 2 } }), parts)).toEqual({ x: 1, y: 2 });
    expect(place(finding("a", "error", { where: { refs: ["R1"] } }), parts)).toEqual({ x: 1, y: 2 });
    expect(place(finding("a", "error", { where: { net: "GND" } }), parts)).toBeNull();
  });
});

describe("the run", () => {
  const plan = [check("a", { last_elapsed_s: 27 }), check("b", { quick: false, last_elapsed_s: 1.2 }),
    check("c", { last_elapsed_s: null }), check("h", { selectable: false })];

  it("estimates the selected checks of the mode", () => {
    const on = selectedIds(plan);
    expect(estimateText(estimate(plan, on))).toBe("3 of 3 checks, about 28 s (some unknown)");
    expect(runLabel("full", estimate(plan, on, "full"))).toBe("Run full · 28 s");
    expect(estimate(plan, on, "quick").total).toBe(2);
    expect(selectedIds(plan, [{ ids: ["a", "b"], on: false }])).toEqual(new Set(["c"]));
    expect(runLabel("quick", estimate(plan, new Set(["c"]), "quick"))).toBe("Run quick");
  });

  it("says whether the results are of what is on disk", () => {
    const run = { mode: "full", started: "2026-12-23T15:02:10" } as Run;
    const at = new Date(run.started).getTime() / 1000;
    expect(boardState(null, null)).toBe("No results yet");
    expect(boardState(run, at - 5)).toBe("Full run · 15:02 · up to date");
    expect(boardState(run, at + 60)).toBe("Full run · 15:02 · changed since the last run");
  });

  it("maps the tabs of the classic form to those of Setup", () => {
    expect([0, 1, 2, 3, null].map(setupTab)).toEqual([1, 2, 6, 3, null]);
  });
});

describe("maps and tables", () => {
  it("opens the map of the group on F.Cu", () => {
    const o = (id: string, layer: string) => ({ id, title: id, kind: "png", layer, case: "full", bbox: [0, 0, 1, 1] as [number, number, number, number] });
    const maps = mapsOf([{ ...row("a", "pass"), overlays: [o("other:x", "F.Cu"), o("density:B", "B.Cu"), o("density:F", "F.Cu")] }]);
    expect(defaultMap("Current", maps)?.id).toBe("density:F");
    expect(defaultMap("EMC", [])).toBeNull();
  });

  it("ranks the parts by margin and never passes one left to compute", () => {
    const rows = [{ ...row("thermal.junction", "warn"), data: { rows: [
      { ref: "R1", scenario: "a", kind: "board", t_junction: 50, t_max: 125, theta_jb: 0 },
      { ref: "U1", scenario: "a", kind: "board", t_max: 125, missing: ["theta_jb"] },
      { ref: "Q1", scenario: "a", kind: "sink", t_junction: 130, t_max: 125 },
    ] } }];
    expect(thermalParts(rows).map((p) => [p.ref, p.status])).toEqual([["Q1", "fail"], ["R1", "pass"], ["U1", "warn"]]);
  });

  it("writes the budget and the tree", () => {
    const budget = [{ ...row("voltage.budget", "warn"), data: { rows: [{ load: "l", scenario: "main", status: "none", reason: "no volts" }] } }];
    expect(budgetLines(budget)[0]).toMatchObject({ voltage: "-", note: "not evaluated: no volts" });
    const node = { volts: 5, parent: null, source: "declared", amps: { main: 1 }, amps_out: {}, watts: { main: 2 } };
    const tree = [{ ...row("current.tree", "pass"), data: { scenarios: ["main"], nodes: [
      { ...node, id: "s", kind: "source", label: "in" }, { ...node, id: "l", kind: "load", label: "x", parent: "s" }] } }];
    expect(treeSections(tree)[0].lines.map((n) => [n.depth, n.values[0]])).toEqual([[0, "1 A, gives 2 W"], [1, "1 A, takes 2 W"]]);
  });
});

describe("via table", () => {
  const via = (amps: number, ratio: number) => ({
    kind: "via", label: "via", x: 1, y: 2, net: "/A", layers: ["F.Cu", "B.Cu"], drill_mm: 0.3, amps, allowed_amps: 1, ratio, case: "c",
  });
  const rows = (data: object | undefined, status: string) =>
    [{ id: "current.vias", group: "Current", title: "Vias", status, findings: [], overlays: [], data }] as never;

  it("sorts by current and judges by ratio", () => {
    const table = viaTable(rows({ rows: [via(0.5, 0.5), via(2, 1.5), via(0.9, 0.9)] }, "fail"));
    expect(table.lines.map((v) => [v.amps, v.status])).toEqual([[2, "fail"], [0.9, "warn"], [0.5, "pass"]]);
    expect(table.old).toBe(false);
  });

  it("knows a run from before the table", () => {
    expect(viaTable(rows({}, "pass")).old).toBe(true);
    expect(viaTable(rows(undefined, "skipped")).old).toBe(false);
    expect(viaTable(rows({ rows: [] }, "info")).old).toBe(false);
  });
});
