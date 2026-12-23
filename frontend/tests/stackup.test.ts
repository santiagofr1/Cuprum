import { describe, expect, it } from "vitest";
import {
  changedCount, COPPER_SCALE, crossSection, setThickness, UNKNOWN_PX, withWhatIf, type StackLayer,
} from "../src/stackup/logic";

const none = { value: null, source: "missing", why: "" };
const layer = (name: string, type: string, value: number | null): StackLayer => ({
  name, type, unit: type === "core" ? "mm" : "µm", editable: type === "core" ? "dielectric_mm" : type === "copper" ? "copper_um" : null,
  thickness: { value, source: value === null ? "missing" : "inferred", why: "" },
  material: none, epsilon_r: none, thermal_w_mk: none, conductivity_s_m: none,
});
const STACK = [layer("F.SilkS", "Top Silk Screen", null), layer("F.Cu", "copper", 35), layer("dielectric 1", "core", 1.5),
  layer("B.Cu", "copper", 35)];

describe("what-if", () => {
  it("lies over the layers it names", () => {
    const rows = withWhatIf(STACK, { copper_um: { "F.Cu": 70 } });
    expect(rows.map((r) => r.tried)).toEqual([null, 70, null, null]);
    expect(rows[1].thickness.value).toBe(35);
  });

  it("drops the tables it empties", () => {
    const one = setThickness({}, "copper_um", "F.Cu", 70);
    expect(one).toEqual({ copper_um: { "F.Cu": 70 } });
    expect(changedCount(setThickness(one, "dielectric_mm", "dielectric 1", 0.8))).toBe(2);
    expect(setThickness(one, "copper_um", "F.Cu", null)).toEqual({});
  });
});

describe("cross-section", () => {
  it("is to scale, with the copper exaggerated", () => {
    const { items, height } = crossSection(withWhatIf(STACK, {}), 300);
    const [silk, top, core, bottom] = items;
    expect(silk.height).toBe(UNKNOWN_PX);
    expect(silk.toScale).toBe(false);
    expect(core.height / top.height).toBeCloseTo(1.5 / (0.035 * COPPER_SCALE));
    expect(bottom.y).toBeCloseTo(core.y + core.height);
    expect(height).toBeCloseTo(300 + UNKNOWN_PX);
  });

  it("follows the what-if", () => {
    const [, top, core] = crossSection(withWhatIf(STACK, { copper_um: { "F.Cu": 70 } })).items;
    expect(core.height / top.height).toBeCloseTo(1.5 / (0.07 * COPPER_SCALE));
  });
});
