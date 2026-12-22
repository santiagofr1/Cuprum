// Point to point resistance: two ends, clicked on the board or typed, 1 A between them (POST /api/resistance).
import { h } from "/static/form_common.js";

const STRINGS = {
  open: "Resistance",
  title: "Point to point resistance",
  hint: "Click two pads or points of one net, or type them (REF.NUM or x,y,layer).",
  measure: "Measure",
  clear: "Clear",
  close: "Close",
  solving: "Solving…",
  value: (ohms) => `${+(ohms * 1000).toPrecision(4)} mΩ`,
  drop: (ohms, net) => `${+(ohms * 1000).toPrecision(4)} mV of drop at 1 A on ${net}`,
};

export function resistanceTool(viewer) {
  let panel = null, result = null, seq = 0, shown = "density", next = 0;
  const button = h("button", { type: "button", id: "res-open", onclick: () => (panel ? close() : open()) }, STRINGS.open);
  const inputs = ["a", "b"].map((id) => h("input", { id: `res-${id}`, spellcheck: false, autocomplete: "off",
    onchange: () => measure(), oninput: () => forget(), onfocus: () => { next = id === "a" ? 0 : 1; } }));
  const out = h("div", { id: "res-out" });

  // drop the result and what it drew
  function forget() {
    seq++;
    result = null;
    out.replaceChildren();
    for (const name of [...viewer.overlays.keys()]) if (name.startsWith("resistance")) viewer.clearOverlay(name);
    viewer.gMarks?.querySelectorAll('[data-mark^="res-"]').forEach((m) => m.remove());
  }

  function clear() {
    forget();
    for (const i of inputs) i.value = "";
    next = 0;
  }

  function open() {
    panel = h("div", { class: "res-panel" }, h("h3", {}, STRINGS.title), h("div", { class: "muted small" }, STRINGS.hint),
      h("label", {}, "A", inputs[0]), h("label", {}, "B", inputs[1]),
      h("div", { class: "btns" }, h("button", { type: "button", id: "res-measure", onclick: () => measure() }, STRINGS.measure),
        h("button", { type: "button", id: "res-clear", onclick: clear }, STRINGS.clear),
        h("button", { type: "button", id: "res-close", onclick: close }, STRINGS.close)),
      out);
    viewer.container.appendChild(panel);
    viewer.setTool(pick);
    button.classList.add("on");
  }

  function close() {
    clear();
    panel?.remove();
    panel = null;
    viewer.setTool(null);
    button.classList.remove("on");
  }

  // a click fills the end that is due: A, then B, then a new measurement
  function pick(info) {
    if (info.kind === "none") return;
    if (next === 0 && result) clear();
    forget();
    inputs[next].value = info.kind === "pad" ? info.pad : `${info.x},${info.y},${info.layer}`;
    viewer.mark(`res-${"ab"[next]}`, info.x, info.y, next ? "out" : "in", 0.6);
    next = 1 - next;
    measure();
  }

  async function measure() {
    const [a, b] = inputs.map((i) => i.value.trim());
    if (!a || !b) return;
    forget();
    const mine = seq;
    out.replaceChildren(h("div", { class: "muted" }, STRINGS.solving));
    let data;
    try {
      const r = await fetch("/api/resistance", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ a, b }) });
      data = await r.json();
      if (!r.ok) throw new Error(data.error || r.statusText);
    } catch (e) {
      if (mine === seq) out.replaceChildren(h("div", { class: "msg err", id: "res-error" }, e.message));
      return;
    }
    if (mine !== seq) return;                       // cleared or asked again meanwhile
    result = data;
    next = 0;
    paint();
  }

  function paint() {
    for (const m of result.maps.filter((m) => m.id === shown)) {
      viewer.setOverlay(`resistance:${m.layer}`, { image: `data:image/png;base64,${m.png_base64}`, bbox: m.bbox }, m.layer);
    }
    viewer.mark("res-a", result.a.x, result.a.y, "in", 0.6);
    viewer.mark("res-b", result.b.x, result.b.y, "out", 0.6);
    const cb = result.maps.find((m) => m.id === shown).colorbar;
    const kinds = new Map(result.maps.map((m) => [m.id, m.title]));
    const select = h("select", { id: "res-map", onchange: () => { shown = select.value; paint(); } },
      [...kinds].map(([id, title]) => h("option", { value: id }, title)));
    select.value = shown;
    out.replaceChildren(h("div", { class: "res-value", id: "res-value" }, STRINGS.value(result.ohms)),
      h("div", { class: "muted small", id: "res-drop" }, STRINGS.drop(result.ohms, result.net)),
      h("label", {}, select),
      h("div", { class: "muted small" }, cb.label),
      h("div", { class: "cb-grad", style: `background: linear-gradient(to right, ${cb.stops.map(([p, c]) => `${c} ${p * 100}%`).join(", ")})` }),
      h("div", { class: "cb-ends small" }, h("span", {}, `${+cb.min.toPrecision(3)} ${cb.unit}`), h("span", {}, `${+cb.max.toPrecision(3)} ${cb.unit}`)));
  }

  viewer.addEventListener("board", () => {          // another board, or this one read again: the old numbers do not hold
    close();
    viewer.tools.prepend(button);
  });
}
