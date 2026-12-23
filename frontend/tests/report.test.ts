import { describe, expect, it } from "vitest";
import { bySource, inputRows, showValue, type Config } from "../src/report/inputs";
import { spot } from "../src/report/thumbs";
import type { Board } from "../src/api/client";
import type { Finding } from "../src/review/logic";

const v = (value: unknown, source = "declared") => ({ value, source, why: null });

const config: Config = {
  environment: { ambient_c: v(30) },
  corners: { current_factor: v(1.25, "default") },
  stackup: [{ layer: "F.Cu", copper_um: v(35, "default") }],
  nets: [{ name: "+12V", kind: v("power", "inferred"), v_max: v(12) }],
  regulators: [],
  parts: [{
    ref: "Q1", value: "MOS", power_w: v(3), heatsink: v(true), theta_jb: v(null, "missing"), t_max_c: v(150),
    theta_jc: v(0.5), theta_cs: v(0.4), sink: v("main"), rated_volts: v(60), rated_watts: v(null),
  }],
  heatsinks: [{ name: "main", parts: ["Q1"], theta_sa: v(1.2) }, { name: "unused", parts: [], theta_sa: v(2) }],
  currents: [{ name: "Load", net: "+12V", scenario: "main", proposed: ["injections"],
    injections: [{ pad: "J1.1", amps: 3 }, { x: 1, y: 2, layer: "F.Cu", amps: -3 }] }],
  tree: { cases: [{ name: "Tree", net: "+12V", scenario: "main", source: "inferred", why: "from the tree",
    injections: [{ pad: "J1.1", amps: 1.234567 }] }] },
};

describe("inputs of the report", () => {
  const rows = inputRows(config);
  const named = (name: string) => rows.find((r) => r.name === name);

  it("lists every value with its source, per group", () => {
    expect([...new Set(rows.map((r) => r.group))]).toEqual(
      ["Environment", "Worst case", "Stackup", "Nets", "Parts", "Heatsinks", "Currents"]);
    expect(named("Q1 MOS theta_jc")?.value).toBe(0.5);
    expect(named("Q1 rated volts")?.value).toBe(60);
    expect(named("Q1 rated watts")).toBeUndefined();
    expect(rows.filter((r) => r.group === "Heatsinks")).toHaveLength(1);
    expect(named("Load on +12V (main)")).toMatchObject({ value: "J1.1 3 A; 1,2 F.Cu -3 A", source: "proposed" });
    expect(named("Tree on +12V (main)")).toMatchObject({ value: "J1.1 1.235 A", source: "inferred", why: "from the tree" });
    expect(Object.fromEntries(bySource(rows)).missing).toBe(1);
  });

  it("shows a value", () => {
    expect([showValue(null), showValue(1.234567), showValue(true)]).toEqual(["-", "1.235", "true"]);
  });
});

describe("thumbnail", () => {
  const board = { layers: [{ name: "F.Cu" }, { name: "B.Cu" }] } as unknown as Board;
  const finding = (where: Finding["where"]) => ({ severity: "error", where }) as Finding;

  it("is of the finding's layer, else of the first; none without a position", () => {
    expect(spot(board, finding({ x: 1, y: 2, layer: "B.Cu" }))?.layer).toBe("B.Cu");
    expect(spot(board, finding({ x: 1, y: 2 }))?.layer).toBe("F.Cu");
    expect(spot(board, finding({ net: "+12V" }))).toBeNull();
  });
});
