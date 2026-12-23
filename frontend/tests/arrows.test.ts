import { describe, expect, it } from "vitest";
import { arrowsPath, arrowsSvg, arrowsWhy, fullScale } from "../src/board/arrows";

describe("current arrows", () => {
  it("points along the current, centred, as long as |J| up to the full scale", () => {
    const d = arrowsPath({ step: 2, points: [[10, 5, 4, 0]] });
    expect(d.startsWith("M9.05 5L10.95 5")).toBe(true);
    const two = arrowsPath({ step: 2, points: [[0, 0, 0, 1], [10, 0, 0, 2], [20, 0, 0, 2]] });
    expect(two.startsWith("M0 -0.475L0 0.475")).toBe(true); // half of the strongest, pointing towards +y
  });

  it("takes the full scale from the 95th percentile", () => {
    const points = Array.from({ length: 100 }, (_, i): [number, number, number, number] => [i, 0, i === 99 ? 1000 : 1, 0]);
    expect(fullScale(points)).toBe(1);
    expect(fullScale([])).toBe(0);
  });

  it("draws nothing where nothing flows", () => {
    expect(arrowsPath({ step: 1, points: [[0, 0, 0, 0]] })).toBe("");
    expect(arrowsSvg({ step: 1, points: [[0, 0, 1, 0]] })).toContain('stroke="#ffffff"');
  });

  it("says why there are none", () => {
    const arrows = { step: 1, points: [] };
    expect(arrowsWhy([{ id: "density:0:F.Cu", arrows }])).toBe("");
    expect(arrowsWhy([{ id: "potential:0:F.Cu" }, null])).toContain("current density maps");
    expect(arrowsWhy([{ id: "density:0:F.Cu" }])).toContain("run the checks again");
  });
});
