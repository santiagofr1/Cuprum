import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BoardDrawing } from "../src/board/drawing";
import { SvgBoard } from "../src/board/svg";
import type { Board } from "../src/board/types";

const board: Board = {
  project: "demo",
  bbox: [0, 0, 20, 10],
  outline: "M0 0H20V10H0Z",
  layers: [{ name: "F.Cu", index: 0, copper_um: 35 }, { name: "B.Cu", index: 1, copper_um: 35 }],
  stackup: { board_thickness_mm: 1.6, dielectrics: [], provenance: "board" },
  nets: [{ code: 1, name: "GND" }, { code: 2, name: "VCC" }],
  copper: { "F.Cu": [{ net: 1, d: "M0 0H1V1Z" }, { net: 2, d: "M2 0H3V1Z" }], "B.Cu": [{ net: 1, d: "M0 2H1V3Z" }] },
  pads: [
    { id: "J1.1", ref: "J1", num: "1", net: 1, layers: ["F.Cu", "B.Cu"], x: 1, y: 1, drill: 1, d: "M0 0H2V2Z" },
    { id: "R1.1", ref: "R1", num: "1", net: 2, layers: ["B.Cu"], x: 5, y: 1, drill: 0, d: "M4 0H6V2Z" },
  ],
  vias: [{ x: 3, y: 3, dia: 0.6, drill: 0.3, net: 1, layers: ["F.Cu", "B.Cu"] }],
  footprints: [{ ref: "J1", value: "", side: "F", x: 1, y: 1, bbox: [0, 0, 2, 2], d: "M0 0H2V2Z" }],
};

let viewer: SvgBoard;
let container: HTMLDivElement;
const all = (selector: string) => [...container.querySelectorAll<SVGElement>(selector)];
const layerOrder = () => all("g.cu").map((g) => g.dataset.layer);

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    disconnect() {}
  });
  container = document.createElement("div");
  document.body.append(container);
  viewer = new SvgBoard(container);
  viewer.setBoard(board);
});

afterEach(() => {
  viewer.destroy();
  container.remove();
  vi.unstubAllGlobals();
});

describe("SvgBoard", () => {
  it("hides a layer and what exists only on it", () => {
    viewer.setLayerVisible("B.Cu", false);
    expect(container.querySelector<SVGElement>('g.cu[data-layer="B.Cu"]')!.style.display).toBe("none");
    expect(container.querySelector<SVGElement>('path[data-id="R1.1"]')!.style.display).toBe("none");
    expect(container.querySelector<SVGElement>('path[data-id="J1.1"]')!.style.display).toBe("");
    viewer.setVisible("vias", false);
    expect(container.querySelector<SVGElement>("g.vias")!.style.display).toBe("none");
  });

  it("highlights the copper, pads and vias of a net until cleared", () => {
    const seen: (number | null)[] = [];
    (viewer as BoardDrawing).addEventListener("net-select", (e) => seen.push(e.detail.net));
    viewer.selectNet(1);
    expect(all("g.hl path")).toHaveLength(2);
    expect(all(".pad-hi").map((n) => n.dataset.id)).toEqual(["J1.1"]);
    expect(all(".via-hi")).toHaveLength(1);
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    expect(all("g.hl path, .pad-hi, .via-hi")).toHaveLength(0);
    expect(seen).toEqual([1, null]);
  });

  it("draws B.Cu on top and fades the far side when flipped", () => {
    expect(layerOrder()).toEqual(["B.Cu", "F.Cu"]);
    expect(container.querySelector('path[data-id="R1.1"]')!.classList.contains("far")).toBe(true);
    viewer.setFlipped(true);
    expect(layerOrder()).toEqual(["F.Cu", "B.Cu"]);
    expect(container.querySelector('path[data-id="R1.1"]')!.classList.contains("far")).toBe(false);
    expect(container.querySelector("path.fp-outline")!.classList.contains("far")).toBe(true);
  });

  it("leaves nothing behind", () => {
    viewer.selectNet(1);
    viewer.destroy();
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    expect(viewer.selectedNet).toBe(1);
    expect(container.children).toHaveLength(0);
  });
});
