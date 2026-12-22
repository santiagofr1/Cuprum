// Heatsink data of the Parts tab: the detail row of a heatsinked part (θjc, θcs, heatsink name and the θsa of that heatsink).
import { field, h, markProposed, P, ring, setSource } from "./form_common.js";

const STRINGS = {
  toggle: "θ",
  toggleTitle: "Heatsink: thermal resistances from the junction to the air",
  hint: "Tj = ambient + θsa × power of every part on the heatsink + P × (θcs + θjc). θsa is for the airflow you have.",
  thetaJc: "θjc",
  thetaCs: "θcs",
  thetaSa: "θsa",
  unit: "K/W",
  name: "Heatsink name",
  ownSink: "its own heatsink, named after the part",
  edited: "edited",
  saWhy: (name) => `heatsink '${name}' to ambient`,
  shared: (refs) => `shared by ${refs.join(", ")}`,
};

// One per render of the tab. The rows share the heatsinks, so a change in one shows in the others at once.
export function heatsinkRows(form) {
  const rows = [];
  const draft = (ref, key) => form.getDeclared(["parts", ref, key]);
  const mounted = (p) => (draft(p.ref, "heatsink") ?? p.heatsink.value) === true;
  const sinkOf = (ref) => draft(ref, "sink") || ref;
  const parts = () => form.config.parts.filter(mounted);
  const names = () => [...new Set([...Object.keys(form.getDeclared(["heatsinks"]) || {}), ...parts().map((p) => sinkOf(p.ref))])].sort();
  const incomplete = (p) => [draft(p.ref, "theta_jc") ?? p.theta_jc.value, draft(p.ref, "theta_cs") ?? p.theta_cs.value,
    form.getDeclared(["heatsinks", sinkOf(p.ref), "theta_sa"])].some((v) => v === null || v === undefined);
  const refreshAll = () => rows.forEach((refresh) => refresh());
  const line = (...kids) => h("div", { class: "hs-line" }, ...kids);
  const unit = () => h("span", { class: "muted" }, STRINGS.unit);

  // {toggle, detail} of one part; `checkbox` is the heatsink box of its main row
  return (p, checkbox) => {
    const own = (key) => field(form, { type: "number", min: 0, path: ["parts", p.ref, key], state: p[key], errorPath: P.part(p.ref, key) });
    const declaredName = () => draft(p.ref, "sink") || "";
    const input = h("input", { type: "text", class: "sink-name", placeholder: p.ref, value: declaredName(), "aria-label": STRINGS.name });
    const nameRing = ring(input, { source: "default", why: STRINGS.ownSink }, P.part(p.ref, "sink"));
    nameRing.addEventListener("click", (e) => e.stopPropagation());
    const setName = (text) => {
      const t = text.trim();
      if (t && t !== p.ref) form.setDeclared(["parts", p.ref, "sink"], t); else form.unsetDeclared(["parts", p.ref, "sink"]);
      refreshAll();
    };
    input.addEventListener("input", () => setName(input.value));
    input.addEventListener("blur", () => { input.value = declaredName(); });
    const chips = h("div", { class: "chips" });
    const sa = h("span", { class: "hs-sa" });
    const shared = h("span", { class: "muted small hs-shared" });
    const buildSa = () => {
      const name = sinkOf(p.ref);
      const w = field(form, { type: "number", min: 0, path: ["heatsinks", name, "theta_sa"], errorPath: `heatsinks.${name}.theta_sa`,
        state: { value: null, source: "missing", why: STRINGS.saWhy(name) } });
      w.querySelector("input").addEventListener("input", refreshAll);
      sa.replaceChildren(h("span", { class: "muted" }, STRINGS.thetaSa), w, unit());
    };
    const detail = h("tr", { class: "hs-detail", "data-hs": p.ref }, h("td", { colspan: 8 }, h("div", { class: "hs-editor" },
      h("div", { class: "muted small" }, STRINGS.hint),
      line(h("span", { class: "muted" }, STRINGS.thetaJc), own("theta_jc"), unit(),
        h("span", { class: "muted" }, STRINGS.thetaCs), own("theta_cs"), unit()),
      line(h("span", { class: "muted" }, STRINGS.name), nameRing), chips,
      line(sa, shared))));
    const toggle = h("button", { type: "button", class: "hs-toggle", title: STRINGS.toggleTitle, onclick: (e) => {
      e.stopPropagation();
      detail.hidden = !detail.hidden;
    } }, STRINGS.toggle);
    const reset = () => { detail.hidden = !(mounted(p) && incomplete(p)); };       // open while data is missing
    reset();
    // whether the row is open stays as the user (or an error of Save) left it
    const refresh = () => {
      toggle.hidden = !mounted(p);
      if (!mounted(p)) {
        detail.hidden = true;
        return;
      }
      const name = sinkOf(p.ref), declared = declaredName();
      if (document.activeElement !== input) input.value = declared;
      setSource(nameRing, declared ? "declared" : "default", declared ? STRINGS.edited : STRINGS.ownSink);
      markProposed(nameRing, form, ["parts", p.ref, "sink"]);
      chips.replaceChildren(...names().map((n) => h("button", { type: "button", class: "chip" + (n === name ? " on" : ""), "data-sink": n,
        onmousedown: (e) => e.preventDefault(), onclick: () => { input.value = n === p.ref ? "" : n; setName(n); } }, n)));
      if (!sa.contains(document.activeElement)) buildSa();
      const on = parts().filter((q) => sinkOf(q.ref) === name).map((q) => q.ref);
      shared.textContent = on.length > 1 ? STRINGS.shared(on) : "";
    };
    checkbox.addEventListener("change", () => { reset(); refreshAll(); });
    form.onConfirm(() => form.unmark(["parts", p.ref, "sink"]));
    rows.push(refresh);
    // the other rows may not exist yet: draw once they all do
    queueMicrotask(refresh);
    return { toggle, detail };
  };
}
