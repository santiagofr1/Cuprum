import { describe, expect, it } from "vitest";
import {
  canon, clone, confirmValue, fieldView, getPath, isDirty, isProposed, markAt, missingCount, normalize, saveBody, setPath, unmark,
  unsetPath, type Draft, type Settings,
} from "../src/settings/draft";

const draft = (d: Partial<Draft>) => normalize(d);
const missing = { value: null, source: "missing", why: "" };

describe("normalize", () => {
  it("gives every table of an empty draft", () => {
    expect(normalize({})).toEqual({
      environment: {}, corners: {}, nets: {}, currents: [], parts: {}, heatsinks: {},
      sources: {}, regulators: {}, loads: {}, links: {}, insulation: {}, barriers: {}, filters: {}, measurements: {},
      enclosure: {}, mounting: {}, holes: {},
    });
  });

  it("drops null and undefined values and empty tables", () => {
    const out = draft({
      environment: { ambient_c: 30, fab: null, airflow: undefined },
      corners: { current_factor: null },
      nets: { a: { v_max: null }, b: { v_max: 0 } },
      parts: { R1: {} },
      heatsinks: { R1: { theta_sa: undefined } },
    });
    expect(out.environment).toEqual({ ambient_c: 30 });
    expect(out.corners).toEqual({});
    expect(out.nets).toEqual({ b: { v_max: 0 } });
    expect(out.parts).toEqual({});
    expect(out.heatsinks).toEqual({});
  });

  it("drops empty copper layers and an empty copper table", () => {
    expect(draft({ environment: { copper_um: { "F.Cu": 70, "B.Cu": undefined } } }).environment)
      .toEqual({ copper_um: { "F.Cu": 70 } });
    expect(draft({ environment: { copper_um: { "F.Cu": null } } }).environment).toEqual({});
  });

  it("keeps a pattern per line of a filter, and drops a filter without any", () => {
    const out = draft({ filters: { "current.vias": { include: [" kind:ground ", ""], exclude: [] }, "emc.stubs": { include: [""] } } });
    expect(out.filters).toEqual({ "current.vias": { include: ["kind:ground"] } });
  });

  it("sends the filters only when they changed, empty when they were removed", () => {
    const declared = { filters: { "current.vias": { include: ["kind:ground"] } } };
    expect("filters" in saveBody(draft(declared), declared)).toBe(false);
    expect(saveBody(draft({}), declared).filters).toEqual({});
  });

  it("keeps the marks of the values a table still has", () => {
    const out = draft({
      environment: { ambient_c: 1, proposed: ["ambient_c", "fab"] },
      corners: { proposed: ["current_factor"] },
      nets: { a: { kind: "power", proposed: ["kind", "v_max"] } },
    });
    expect(out.environment.proposed).toEqual(["ambient_c"]);
    expect(out.corners).toEqual({});
    expect(out.nets.a.proposed).toEqual(["kind"]);
  });

  it("writes a zero fault current only when it is marked, and a scenario only when it is not main", () => {
    const base = { name: "c", net: "n", injections: [{ pad: "J1.1", amps: 1 }] };
    expect(draft({ currents: [{ ...base, fault_amps: 0, scenario: "main" }] }).currents[0]).toEqual(base);
    expect(draft({ currents: [{ ...base, fault_amps: 5, scenario: "x" }] }).currents[0])
      .toEqual({ ...base, fault_amps: 5, scenario: "x" });
    expect(draft({ currents: [{ ...base, proposed: ["fault_amps", "injections"] }] }).currents[0])
      .toEqual({ ...base, fault_amps: 0, proposed: ["fault_amps", "injections"] });
  });

  it("keeps the order of the keys and copies the injections", () => {
    const injections = [{ pad: "J1.1", amps: 1 }];
    const out = draft({ currents: [{ name: "c", net: "n", injections }] });
    expect(Object.keys(out.currents[0])).toEqual(["name", "net", "injections"]);
    expect(out.currents[0].injections[0]).not.toBe(injections[0]);
  });
});

describe("paths and marks", () => {
  it("sets, gets and unsets, making the tables on the way", () => {
    const d = draft({});
    setPath(d, ["environment", "copper_um", "F.Cu"], 70);
    setPath(d, ["nets", "+12V", "v_max"], 12);
    expect(getPath(d, ["environment", "copper_um", "F.Cu"])).toBe(70);
    expect(getPath(d, ["nets", "+12V", "v_max"])).toBe(12);
    expect(getPath(d, ["parts", "R1", "power_w"])).toBeUndefined();
    unsetPath(d, ["nets", "+12V", "v_max"]);
    unsetPath(d, ["parts", "R1", "power_w"]);
    expect(normalize(d).nets).toEqual({});
  });

  it("marks every copper layer with copper_um, and cases by injections and fault_amps", () => {
    expect(markAt(["environment", "copper_um", "F.Cu"])).toEqual({ table: ["environment"], key: "copper_um" });
    expect(markAt(["currents", 0, "fault_amps"])).toEqual({ table: ["currents", 0], key: "fault_amps" });
    const d = draft({
      environment: { copper_um: { "F.Cu": 70 }, proposed: ["copper_um"] },
      currents: [{ name: "c", net: "n", injections: [], proposed: ["injections"] }],
    });
    expect(isProposed(d, ["environment", "copper_um", "B.Cu"])).toBe(true);
    expect(isProposed(d, ["currents", 0, "injections"])).toBe(true);
    unmark(d, ["environment", "copper_um", "B.Cu"]);
    expect(d.environment.proposed).toBeUndefined();
  });

  it("removes the mark of a value that is changed", () => {
    const d = draft({ nets: { a: { kind: "power", v_max: 5, proposed: ["kind", "v_max"] } } });
    setPath(d, ["nets", "a", "v_max"], 6);
    expect(d.nets.a.proposed).toEqual(["kind"]);
  });

  it("confirms one value: unmarked, and declared when only the server had it", () => {
    const d = draft({ nets: { a: { kind: "power", proposed: ["kind"] } } });
    confirmValue(d, ["nets", "a", "kind"], { value: "power", source: "proposed", why: "" });
    confirmValue(d, ["nets", "a", "v_max"], { value: 12, source: "inferred", why: "" });
    confirmValue(d, ["nets", "b", "v_max"], missing);
    expect(d.nets).toEqual({ a: { kind: "power", v_max: 12 } });
  });
});

describe("dirty", () => {
  it("compares what would be saved, whatever the order of the keys", () => {
    const declared = { environment: { ambient_c: 30, fab: "generic" } };
    const d = normalize(clone(declared));
    expect(isDirty(d, declared)).toBe(false);
    setPath(d, ["nets", "a", "v_max"], undefined);
    expect(isDirty(d, declared)).toBe(false);
    setPath(d, ["environment", "ambient_c"], 31);
    expect(isDirty(d, declared)).toBe(true);
    expect(canon({ b: 1, a: [2] })).toBe('{"a":[2],"b":1}');
  });
});

describe("what a field shows", () => {
  const state = { value: 25, source: "default", why: "nothing says" };
  const view = (d: Draft, loaded: object) => fieldView(d, loaded, ["environment", "ambient_c"], state);

  it("the server's value, the draft over it, proposed and removed", () => {
    expect(view(draft({}), {})).toEqual(state);
    expect(view(draft({ environment: { ambient_c: 40 } }), {})).toEqual({ value: 40, source: "declared", why: "edited" });
    expect(view(draft({ environment: { ambient_c: 40, proposed: ["ambient_c"] } }), {}).source).toBe("proposed");
    expect(view(draft({}), { environment: { ambient_c: 40 } })).toMatchObject({ value: null, source: "missing" });
  });
});

describe("missing", () => {
  it("counts the values nothing gives and the draft does not either", () => {
    const given = { value: 1, source: "inferred", why: "" };
    const config = {
      environment: { ambient_c: given }, corners: {}, stackup: [{ layer: "F.Cu", copper_um: missing }],
      nets: [{ name: "a", kind: given, v_max: missing }],
      parts: [{ ref: "Q1", power_w: missing, heatsink: { value: false, source: "default", why: "" }, t_max_c: given,
        theta_jb: missing, theta_jc: missing, theta_cs: missing }],
    } as unknown as Settings;
    expect(missingCount(config, draft({}))).toBe(4);
    expect(missingCount(config, draft({ nets: { a: { v_max: 5 } } }))).toBe(3);
    expect(missingCount(config, draft({ parts: { Q1: { heatsink: true } } }))).toBe(5); // jc and cs instead of jb
  });
});

describe("the what-if stackup", () => {
  it("is sent only when it changed, empty when it was cleared", () => {
    const declared = { what_if: { copper_um: { "F.Cu": 70 } } };
    expect("what_if" in saveBody(normalize(declared), declared)).toBe(false);
    expect(saveBody(normalize({}), declared).what_if).toEqual({});
    expect(saveBody(normalize(declared), {}).what_if).toEqual(declared.what_if);
    expect("what_if" in normalize({ what_if: { copper_um: {} } })).toBe(false);
  });
});

describe("isolation", () => {
  const loaded = {
    insulation: { pollution_degree: 2, proposed: ["pollution_degree"] },
    barriers: { mains: { a: ["/L"], b: ["/OUT"], insulation: "basic" } },
  };

  it("keeps the values, the marks and a barrier that has none yet", () => {
    const out = draft({ ...loaded, barriers: { ...loaded.barriers, added: {} } });
    expect(out.insulation).toEqual(loaded.insulation);
    expect(out.barriers).toEqual({ ...loaded.barriers, added: {} });
  });

  it("is saved only when it changed, and empty when the last barrier was removed", () => {
    const same = draft(loaded as Partial<Draft>);
    expect(saveBody(same, loaded)).not.toHaveProperty("insulation");
    expect(saveBody(same, loaded)).not.toHaveProperty("barriers");
    const out = saveBody(draft({ ...(loaded as Partial<Draft>), barriers: {} }), loaded);
    expect(out.barriers).toEqual({});
    expect(out).not.toHaveProperty("insulation");
  });
});
