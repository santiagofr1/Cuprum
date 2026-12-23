import { describe, expect, it } from "vitest";
import {
  missingCount, normalize, previewBody, saveBody, setPath, type Draft, type Settings,
} from "../src/settings/draft";
import { blockPads, fieldState, needed, treeNodes, type Inferred, type Tree } from "../src/settings/tree";

const source = { supply: ["J1.1"], ground: ["J1.2"], volts: 12 };
const load = { supply: ["J2.1"], ground: ["J2.2"], amps: 0.5 };
const declared = { sources: { in: source }, loads: { x: load } };
const draft = (d: Partial<Draft>) => normalize(d);
const u1: Inferred = {
  ref: "U1", type: "switching", vin_net: "a", vout_net: "b", sw_net: "s", vout: { value: 5, source: "inferred", why: "FB" },
};
const computed = (kind: string, name: string) => ({ id: `${kind}:${name}`, kind, name, label: name, net: "n", volts: 5,
  parent: null, amps: { main: 0.5 }, amps_out: { main: null }, watts: { main: 2.5 }, source: "declared", why: "" });
const tree = (nodes: object[], problems: string[] = []) => ({ nodes, problems, errors: [] }) as unknown as Tree;

describe("saving the tree", () => {
  it("leaves out the tables that did not change", () => {
    expect(Object.keys(saveBody(draft(declared), declared))).toEqual(
      ["environment", "corners", "nets", "currents", "parts", "heatsinks"]);
  });

  it("sends a changed table, and {} when its last entry was removed", () => {
    const d = draft(structuredClone(declared));
    setPath(d, ["sources", "in", "volts"], 9);
    delete d.loads.x;
    const body = saveBody(d, declared);
    expect(body.sources!.in.volts).toBe(9);
    expect(body.loads).toEqual({});
    expect(body).not.toHaveProperty("links");
  });

  it("keeps an empty source, not an empty regulator or link; marks of removed values go", () => {
    const d = draft({ sources: { s: {} }, regulators: { U1: {} }, links: { R1: { a: undefined } },
      loads: { x: { amps: 1, proposed: ["amps", "supply"] } } });
    expect(d.sources).toEqual({ s: {} });
    expect(d.regulators).toEqual({});
    expect(d.links).toEqual({});
    expect(d.loads.x).toEqual({ amps: 1, proposed: ["amps"] });
  });

  it("previews without the incomplete entries", () => {
    const body = previewBody(draft({ sources: { s: { volts: 1 } }, loads: { x: load },
      links: { R1: { a: ["R1.1"] }, R2: { enabled: false } } }));
    expect(body).toEqual({ sources: {}, loads: { x: load }, regulators: {}, links: { R2: { enabled: false } } });
  });

  it("counts the required fields of the tree as missing", () => {
    const config = { environment: {}, corners: {}, stackup: [], nets: [], parts: [] } as unknown as Settings;
    expect(missingCount(config, draft({ sources: { s: { volts: 1 } }, loads: { x: {} } }))).toBe(5);
    expect(missingCount(config, draft(declared))).toBe(0);
  });
});

describe("the blocks of the tree", () => {
  it("adds the declared entries the computed tree lacks and the inferred regulators", () => {
    const d = draft({ loads: { x: load, y: {} }, links: { R1: { enabled: false } } });
    const got = treeNodes(d, tree([computed("load", "x"), computed("load", "gone")]), [u1]);
    expect(got.map((n) => [n.id, n.note])).toEqual([["load:x", ""], ["load:y", "incomplete"], ["link:R1", "removed"],
      ["regulator:U1", "inferred, not in the tree"]]);
    expect(got[0].lines).toEqual(["5 V · 2.5 W", "0.5 A"]);
  });

  it("says what is needed", () => {
    expect(needed("load", "x", draft({ loads: { x: { amps: 1 } } }), null, [])).toEqual(["supply", "ground"]);
    expect(needed("regulator", "U9", draft({}), null, [])).toEqual(["type", "volts"]);
    expect(needed("regulator", "U1", draft({}), tree([], ["U1: x: declare `output` in [regulators.U1]"]), [u1]))
      .toEqual(["output"]);
  });

  it("shows what is inferred, and defaults as placeholders", () => {
    expect(fieldState("regulator", "U1", "volts", draft({}), null, [u1]).state).toEqual(
      { value: 5, source: "inferred", why: "FB" });
    const efficiency = fieldState("regulator", "U1", "efficiency", draft({}), null, [u1]);
    expect([efficiency.state.value, efficiency.state.source, efficiency.placeholder]).toEqual([null, "default", "0.85"]);
    expect(fieldState("source", "s", "volts", draft({}), null, []).state.source).toBe("missing");
  });

  it("rings supply pads and ground pads apart", () => {
    expect(blockPads(draft(declared), "source", "in")).toEqual([{ pad: "J1.1", severity: "in" }, { pad: "J1.2", severity: "out" }]);
  });
});
