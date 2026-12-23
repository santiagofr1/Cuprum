import { describe, expect, it } from "vitest";
import { missingKinds, probeLayer, quantities, reading, type Pin, type ProbeValue } from "../src/probe/logic";

const value = (kind: string, name: string, v: number | null, stored = true): ProbeValue =>
  ({ map_id: `${kind}:${name}:F.Cu`, kind, label: kind, value: v, unit: "mV", case: name, stored });
const pin = (n: number, values: ProbeValue[]): Pin => ({ n, x: n, y: n, layer: "F.Cu", net: "GND", values, error: "" });

describe("quantities", () => {
  const pins = [
    pin(1, [value("potential", "one", null), value("potential", "two", 10), value("temperature", "s", 30)]),
    pin(2, [value("potential", "one", null), value("potential", "two", 4), value("temperature", "s", null)]),
  ];

  it("reads every pin from one case and takes the difference from pin 1", () => {
    const [volts, heat] = quantities(pins, "two");
    expect(volts).toMatchObject({ kind: "potential", case: "two" });
    expect(volts.rows.map((r) => [r.value, r.delta])).toEqual([[10, null], [4, -6]]);
    expect(heat.rows.map((r) => [r.value, r.delta])).toEqual([[30, null], [null, null]]);
  });

  it("takes a case with a value when the wanted one is not of that kind", () => {
    expect(quantities(pins, "s")[0].case).toBe("two");
    expect(quantities(pins, "one")[0].case).toBe("one"); // the case on the board, even where it has no copper
  });

  it("names what the run does not have", () => {
    expect(missingKinds(pins)).toEqual(["Current density", "Copper self-heating"]);
  });
});

it("probes the layer of the map looked at, else of the copper clicked, else the side in front", () => {
  const layers = ["F.Cu", "B.Cu"], on = { "F.Cu": true, "B.Cu": true };
  expect(probeLayer("B.Cu", "F.Cu", layers, on, false)).toBe("B.Cu");
  expect(probeLayer(undefined, "B.Cu", layers, on, false)).toBe("B.Cu");
  expect(probeLayer("", undefined, layers, on, false)).toBe("F.Cu");
  expect(probeLayer(undefined, undefined, layers, on, true)).toBe("B.Cu");
});

it("writes a value with four figures", () => {
  expect(reading(12.34567, "mV")).toBe("12.35 mV");
  expect(reading(0.5, "")).toBe("0.5");
});
