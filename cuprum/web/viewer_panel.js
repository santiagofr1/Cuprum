// Layer panel and view tools of the viewer.
const STRINGS = {
  layers: "Layers",
  pads: "Pads",
  vias: "Vias",
  footprints: "Parts",
  references: "References",
  overlays: "Maps",
  flip: "View from below",
  fit: "Fit",
};

export function buildPanel(v) {
  if (v.panel) v.panel.remove();
  if (v.tools) v.tools.remove();
  const panel = document.createElement("div");
  panel.className = "layer-panel";
  panel.innerHTML = `<h3>${STRINGS.layers}</h3>`;
  const row = (label, checked, onChange, color) => {
    const l = document.createElement("label");
    const c = document.createElement("input");
    c.type = "checkbox"; c.checked = checked;
    c.addEventListener("change", () => onChange(c.checked));
    l.appendChild(c);
    if (color) {
      const sw = document.createElement("span");
      sw.className = "swatch"; sw.style.background = color;
      l.appendChild(sw);
    }
    l.appendChild(document.createTextNode(label));
    panel.appendChild(l);
  };
  for (const name of v.layerNames) {
    row(name, v.layerVisible[name], (on) => { v.layerVisible[name] = on; v._applyVisibility(); },
      v.layerColors[name]);
  }
  panel.appendChild(document.createElement("hr"));
  for (const key of ["pads", "vias", "footprints", "references", "overlays"]) {
    row(STRINGS[key], v.visible[key], (on) => { v.visible[key] = on; v._applyVisibility(); });
  }
  panel.appendChild(document.createElement("hr"));
  const flipRow = document.createElement("label");
  const flip = document.createElement("input");
  flip.type = "checkbox"; flip.checked = v.flipped;
  flip.addEventListener("change", () => v.setFlipped(flip.checked));
  flipRow.append(flip, document.createTextNode(STRINGS.flip));
  panel.appendChild(flipRow);
  v.panel = panel;
  v.container.appendChild(panel);

  const tools = document.createElement("div");
  tools.className = "view-tools";
  const fit = document.createElement("button");
  fit.type = "button"; fit.textContent = STRINGS.fit;
  fit.addEventListener("click", () => v.fit());
  tools.appendChild(fit);
  v.tools = tools;
  v.container.appendChild(tools);
}
