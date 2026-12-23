import { describe, expect, it } from "vitest";
import { addPoint, dirOf, forget, freeName, propose, removePoint, sumState, totalOf, type CaseMemory } from "../src/settings/currents";
import type { Case } from "../src/settings/draft";

const memory = (): CaseMemory => ({ dirs: new Map(), proposed: new Map(), totals: new Map() });
const empty = (): Case => ({ name: "c", net: "n", injections: [] });
const amps = (c: Case) => c.injections.map((i) => i.amps);

describe("current cases", () => {
  it("takes the first point as the entry and remembers directions at zero", () => {
    const m = memory(), c = empty();
    addPoint(m, c, { pad: "J1.1", amps: 0 });
    addPoint(m, c, { pad: "Q1.2", amps: 0 });
    expect(c.injections.map((i) => dirOf(m, c, i))).toEqual([1, -1]);
    expect(sumState(c)).toBe("warn");
  });

  it("splits a total per part, then per pad, and follows the points", () => {
    const m = memory(), c = empty();
    propose(m, c, [{ pad: "J1.2", dir: 1, why: "w" }, { pad: "Q1.2", dir: -1, why: "w" }, { pad: "Q2.2", dir: -1, why: "w" }]);
    m.totals.set("c", 14.5);
    addPoint(m, c, { pad: "Q2.3", amps: 0 });
    expect(amps(c)).toEqual([14.5, -7.25, -3.625, -3.625]);
    removePoint(m, c, 3);
    expect(amps(c)).toEqual([14.5, -7.25, -7.25]);
    expect(sumState(c)).toBe("ok");
    expect(totalOf(m, c)).toBe(14.5);
    c.injections[1].amps = -1;
    expect(sumState(c)).toBe("bad");
  });

  it("unmarks a case whose points change and forgets a deleted one", () => {
    const m = memory(), c: Case = { ...empty(), proposed: ["injections", "fault_amps"] };
    propose(m, c, [{ pad: "J1.2", dir: 1, why: "w" }]);
    expect(c.proposed).toEqual(["fault_amps"]);
    forget(m, c);
    expect([m.dirs.size, m.proposed.size]).toEqual([0, 0]);
  });

  it("names a case after its net", () => {
    expect(freeName([{ ...empty(), name: "V" }], "/V")).toBe("V 2");
  });
});
