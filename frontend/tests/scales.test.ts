import { describe, expect, it } from "vitest";
import { drawn, isAuto, middle, PALETTES, PROBLEMS, reportScales, views, type Choice } from "../src/scales/logic";

const bar = { min: 0, max: 50, unit: "mV", label: "potential", stops: [[0, "#000000"], [1, "#ffffff"]] };
const map = (id: string, min = 0, max = 50, values = true) => ({
  id, title: id, kind: "image", layer: "F.Cu", case: "c", bbox: [0, 0, 1, 1] as [number, number, number, number],
  colorbar: { ...bar, min, max }, values,
});

describe("drawn", () => {
  it("is the map as it is without a choice", () => {
    expect(drawn(bar, {})).toEqual({ bar, log: false, hide: false, problem: "" });
    expect(isAuto({ palette: "default", log: false })).toBe(true);
  });

  it("takes manual ends and a palette", () => {
    const d = drawn(bar, { max: 10, palette: "viridis", hide: true });
    expect(d.bar).toMatchObject({ min: 0, max: 10, stops: PALETTES.viridis });
    expect(d.hide).toBe(true);
  });

  it("falls back to automatic when the ends are the wrong way round", () => {
    expect(drawn(bar, { min: 60 })).toMatchObject({ bar: { min: 0, max: 50 }, problem: PROBLEMS.order });
  });

  it("starts a log scale three decades down when the minimum is not above zero", () => {
    expect(drawn(bar, { log: true }).bar.min).toBe(0.05);
    expect(drawn(bar, { log: true }).problem).toBe("");
    expect(drawn(bar, { log: true, min: 0 }).problem).toBe(PROBLEMS.logMin);
    expect(drawn({ ...bar, min: -5, max: -1 }, { log: true })).toMatchObject({ log: false, problem: PROBLEMS.logRange });
    expect(drawn({ ...bar, min: -5, max: 0 }, { log: true, max: 5 })).toMatchObject({ log: false, problem: PROBLEMS.logRange });
    expect(middle({ ...bar, min: 1, max: 100 }, true)).toBe(10);
  });
});

describe("views", () => {
  const choices: Record<string, Choice> = { "potential:0:F.Cu": { palette: "inferno" } };

  it("draws the stored picture of a map nothing was chosen for", () => {
    expect(views([map("potential:0:B.Cu")], choices).looks).toEqual([null]);
    expect(views([null], choices)).toMatchObject({ bars: [null], looks: [null] });
  });

  it("asks for the chosen scale", () => {
    expect(views([map("potential:0:F.Cu")], choices).looks).toEqual([{ min: 0, max: 50, palette: "inferno" }]);
  });

  it("shares the range and what was chosen between two maps of one quantity", () => {
    const pair = views([map("potential:0:B.Cu", -2, 10), map("potential:0:F.Cu", 0, 30)], choices);
    expect(pair.shared).toBe(true);
    expect(pair.looks).toEqual([{ min: -2, max: 30, palette: "inferno" }, { min: -2, max: 30, palette: "inferno" }]);
    expect(pair.bars[0]!.ids).toEqual(["potential:0:B.Cu", "potential:0:F.Cu"]);
  });

  it("leaves a map without stored values as it is", () => {
    const pair = views([map("potential:0:F.Cu", 0, 50, false), map("potential:0:B.Cu")], choices);
    expect(pair.shared).toBe(false);
    expect(pair.bars[0]).toMatchObject({ adjustable: false, bar: { min: 0, max: 50 } });
    expect(pair.looks).toEqual([null, null]);
  });
});

it("gives the report the choices of the maps of the run", () => {
  const choices: Record<string, Choice> = { "a:0": { log: true }, "b:0": { max: 3 }, gone: { max: 1 } };
  expect(JSON.parse(reportScales([map("a:0"), map("b:0", 0, 50, false), map("c:0")], choices)))
    .toEqual({ "a:0": { min: 0.05, max: 50, scale: "log" } });
  expect(reportScales([map("c:0")], choices)).toBe("");
});
