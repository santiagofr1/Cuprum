import { describe, expect, it } from "vitest";
import { COLUMN_GAP, NODE_WIDTH, ROW_GAP, treeLayout, type LayoutNode } from "../src/settings/treeLayout";

const n = (kind: LayoutNode["kind"], name: string, parent?: string): LayoutNode =>
  ({ id: `${kind}:${name}`, kind, parent, height: 80 });
const x = (column: number) => column * (NODE_WIDTH + COLUMN_GAP);

describe("treeLayout", () => {
  it("puts each kind in its column, the children level with their parent", () => {
    const at = treeLayout([n("source", "in"), n("regulator", "U1", "source:in"), n("link", "R1", "regulator:U1"),
      n("load", "a", "link:R1")]);
    expect(Object.values(at).map((p) => p.x)).toEqual([x(0), x(1), x(2), x(3)]);
    expect(new Set(Object.values(at).map((p) => p.y))).toEqual(new Set([0]));
  });

  it("leaves no room for a kind without blocks", () => {
    const at = treeLayout([n("source", "in"), n("load", "a", "source:in")]);
    expect(at["load:a"].x).toBe(x(1));
  });

  it("orders by parent so that the edges do not cross", () => {
    // by name the loads of U2 would come first
    const at = treeLayout([n("source", "in"), n("regulator", "U1", "source:in"), n("regulator", "U2", "source:in"),
      n("load", "a", "regulator:U2"), n("load", "b", "regulator:U1"), n("load", "c", "regulator:U1")]);
    expect(at["load:b"].y).toBeLessThan(at["load:c"].y);
    expect(at["load:c"].y).toBeLessThan(at["load:a"].y);
    expect(at["load:c"].y - at["load:b"].y).toBe(80 + ROW_GAP);
  });

  it("places blocks without a parent and loops without overlapping", () => {
    const at = treeLayout([n("load", "a"), n("load", "b"), n("regulator", "U1", "regulator:U2"),
      n("regulator", "U2", "regulator:U1"), n("load", "c", "source:gone")]);
    expect(Object.keys(at).length).toBe(5);
    expect(new Set(Object.values(at).map((p) => `${p.x},${p.y}`)).size).toBe(5);
  });
});
