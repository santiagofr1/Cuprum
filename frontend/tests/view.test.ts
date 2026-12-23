import { describe, expect, it } from "vitest";
import type { Box, View } from "../src/board/types";
import { displayX, fitView, flipTransform, frameView, toDisplay, viewBox, zoomAt, zoomToView } from "../src/board/view";

const bbox: Box = [10, 20, 110, 70]; // 100 x 50 mm
const size = { w: 1000, h: 800 };

describe("view", () => {
  it("fits the board with a margin, centred", () => {
    const v = fitView(bbox, size);
    expect(v).toEqual({ cx: 60, cy: 45, s: (1000 / 100) * 0.92 });
    expect(viewBox({ cx: 60, cy: 45, s: 10 }, size)).toBe("10 5 100 80");
  });

  it("zooms keeping the point under the cursor", () => {
    const view: View = { cx: 60, cy: 45, s: 8 };
    const before = toDisplay(view, size, 700, 100);
    const zoomed = zoomAt(view, size, 700, 100, 1.15);
    expect(zoomed.s).toBeCloseTo(9.2);
    const after = toDisplay(zoomed, size, 700, 100);
    expect(after[0]).toBeCloseTo(before[0]);
    expect(after[1]).toBeCloseTo(before[1]);
  });

  it("limits the scale", () => {
    const view: View = { cx: 0, cy: 0, s: 1 };
    expect(zoomAt(view, size, 0, 0, 1e9).s).toBe(400);
    expect(zoomAt(view, size, 0, 0, 1e-9).s).toBe(0.5);
  });

  it("mirrors the board about its middle when seen from below", () => {
    expect(displayX(bbox, false, 30)).toBe(30);
    expect(displayX(bbox, true, 30)).toBe(90);
    expect(displayX(bbox, true, displayX(bbox, true, 30))).toBe(30);
    expect(flipTransform(bbox, false)).toBe("");
    expect(flipTransform(bbox, true)).toBe("translate(120 0) scale(-1 1)");
    expect(zoomToView(bbox, true, size, 30, 40, 8)).toEqual({ cx: 90, cy: 40, s: 100 });
    expect(frameView(bbox, true, size, [[20, 30, 30, 40], [30, 30, 40, 50]], 1.5)).toEqual({ cx: 90, cy: 40, s: 800 / 29 });
  });
});
