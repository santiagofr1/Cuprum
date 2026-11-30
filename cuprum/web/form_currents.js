// Corrientes tab: DC current cases. Each case injects current at pads of one net; the sum must be 0.
import { field, h, P, ring } from "./form_common.js";

const STRINGS = {
  newCase: "Nuevo caso",
  name: "Nombre del caso",
  net: "Red",
  searchNet: "Buscar red…",
  create: "Crear",
  cancel: "Cancelar",
  none: "Todavía no hay casos. Creá uno con «Nuevo caso».",
  pickPads: "Elegir pads",
  pickDone: "Terminar de elegir",
  freePoint: "Punto libre",
  remove: "Quitar",
  delCase: "Borrar caso",
  fault: "Corriente de falla (A)",
  entra: "entra",
  sale: "sale",
  amps: "A",
  sum: "Suma",
  padHint: "Hacé clic en un pad de la red %NET% (Esc para terminar).",
  freeHint: "Hacé clic sobre cobre de la red %NET% (Esc para terminar).",
  wrongNet: (pad, net, want) => `El pad ${pad} está en la red «${net}», no en «${want}». Se ignora.`,
  notPad: "Ahí no hay un pad. Hacé clic sobre un pad.",
  wrongCopper: (net, want) => `Ahí hay cobre de «${net || "sin red"}», no de «${want}». Se ignora.`,
  dup: (pad) => `El pad ${pad} ya está en el caso.`,
  needName: "Poné un nombre y elegí una red.",
  dupName: "Ya hay un caso con ese nombre.",
  noFault: "sin fusible: no se chequea",
  fuse: (ref) => `fusible ${ref}`,
};

const dirOf = new WeakMap(); // injection -> -1 | 1 (kept apart so zero amps still remember the direction)
const dir = (inj) => dirOf.get(inj) ?? (inj.amps < 0 ? -1 : 1);

export function renderCurrents(form, body) {
  const st = form.cur || (form.cur = { selected: null, mode: null, msg: "", creating: false });
  const cases = () => form.draft.currents || (form.draft.currents = []);
  const current = () => cases()[st.selected];
  const sumOf = (c) => c.injections.reduce((a, i) => a + i.amps, 0);
  const sumOk = (c) => Math.abs(sumOf(c)) < 1e-6;
  const fmt = (v) => String(Math.round(v * 1e6) / 1e6).replace(".", ",");

  const stop = () => { st.mode = null; form.viewer.setPicker(null); };
  form.onLeave = () => { stop(); form.viewer.clearMarks(); };

  function marks() {
    const v = form.viewer;
    v.clearMarks();
    const c = current();
    if (!c) return;
    c.injections.forEach((inj, j) => {
      const p = inj.pad ? form.padById(inj.pad) : inj;
      if (p) v.mark(`inj-${j}`, p.x, p.y, dir(inj) > 0 ? "entra" : "sale", 2);
    });
  }

  function select(i) {
    stop();
    st.selected = i;
    st.msg = "";
    const c = current();
    if (c) form.selectNetByName(c.net);
    draw();
  }

  function pick(info) {
    const c = current();
    if (!c) return;
    st.msg = "";
    if (st.mode === "pad") {
      if (info.kind !== "pad") st.msg = STRINGS.notPad;
      else if (info.netName !== c.net) st.msg = STRINGS.wrongNet(info.pad, info.netName, c.net);
      else if (c.injections.some((i) => i.pad === info.pad)) st.msg = STRINGS.dup(info.pad);
      else c.injections.push({ pad: info.pad, amps: 0 });
    } else if (st.mode === "free") {
      if (info.kind === "none" || info.netName !== c.net) st.msg = STRINGS.wrongCopper(info.netName, c.net);
      else c.injections.push({ x: info.x, y: info.y, layer: info.layer, amps: 0 });
    }
    form.touch();
    draw(true);
  }

  function setMode(mode) {
    if (st.mode === mode) { stop(); st.msg = ""; } else {
      st.mode = mode;
      st.msg = (mode === "pad" ? STRINGS.padHint : STRINGS.freeHint).replace("%NET%", `«${current().net}»`);
      form.viewer.setPicker(pick);
    }
    draw();
  }
  form.onEscape = () => { if (st.mode) { stop(); st.msg = ""; draw(); } };

  function newCasePanel() {
    const name = h("input", { type: "text", placeholder: STRINGS.name, class: "wide" });
    const search = h("input", { type: "search", placeholder: STRINGS.searchNet, class: "wide" });
    const names = form.config.nets.map((n) => n.name).filter((n) => !n.startsWith("unconnected-"));
    const select_ = h("select", { size: 6, class: "wide" });
    const fill = () => {
      const t = search.value.trim().toLowerCase();
      select_.replaceChildren(...names.filter((n) => n.toLowerCase().includes(t)).map((n) => h("option", { value: n }, n)));
      if (select_.options.length) select_.selectedIndex = 0;
    };
    search.addEventListener("input", fill);
    fill();
    const err = h("div", { class: "msg err" });
    const create = () => {
      const nm = name.value.trim(), net = select_.value;
      if (!nm || !net) { err.textContent = STRINGS.needName; return; }
      if (cases().some((c) => c.name === nm)) { err.textContent = STRINGS.dupName; return; }
      cases().push({ name: nm, net, injections: [] });
      st.creating = false;
      form.touch();
      select(cases().length - 1);
    };
    return h("div", { class: "panel-box" }, name, search, select_, err,
      h("div", { class: "btns" },
        h("button", { type: "button", class: "primary", id: "case-create", onclick: create }, STRINGS.create),
        h("button", { type: "button", onclick: () => { st.creating = false; draw(); } }, STRINGS.cancel)));
  }

  function detail(i, c) {
    const sum = h("span", { class: "sum" });
    const refreshSum = () => {
      sum.textContent = `${STRINGS.sum}: ${fmt(sumOf(c))} ${STRINGS.amps}`;
      sum.className = "sum " + (sumOk(c) ? "ok" : "bad");
      sum.dataset.path = P.cur(i, ".injections");
      sum.dataset.value = String(sumOf(c));
    };
    const update = () => { refreshSum(); form.touch(); marks(); listItem(i); };
    const rows = c.injections.map((inj, j) => {
      const label = inj.pad ? inj.pad : `(${inj.x}; ${inj.y}) ${inj.layer}`;
      const amps = h("input", { type: "number", class: "num", min: 0, step: "any", value: String(Math.abs(inj.amps)) });
      const btn = h("button", { type: "button", class: "dir " + (dir(inj) > 0 ? "in" : "out"), "data-dir": "" },
        dir(inj) > 0 ? STRINGS.entra : STRINGS.sale);
      const apply = () => { inj.amps = dir(inj) * (Number(amps.value) || 0); update(); };
      amps.addEventListener("input", apply);
      btn.addEventListener("click", () => {
        dirOf.set(inj, -dir(inj));
        btn.textContent = dir(inj) > 0 ? STRINGS.entra : STRINGS.sale;
        btn.className = "dir " + (dir(inj) > 0 ? "in" : "out");
        apply();
      });
      const where = inj.pad ? form.padById(inj.pad) : inj;
      return h("tr", { "data-path": P.inj(i, j) },
        h("td", { class: "name pickable", "data-pad": inj.pad || "", onclick: () => where && form.viewer.zoomTo(where.x, where.y, 14) }, label),
        h("td", {}, ring(amps, { source: "declared", why: "" }, P.inj(i, j, ".amps"))), h("td", {}, btn),
        h("td", {}, h("button", { type: "button", class: "x", title: STRINGS.remove, onclick: () => {
          c.injections.splice(j, 1);
          form.touch();
          draw(true);
        } }, "×")));
    });
    refreshSum();
    const fuse = form.config.fuses.filter((f) => f.nets.includes(c.net)).map((f) => ({ ref: f.ref, amps: f.amps }))
      .sort((a, b) => a.amps - b.amps)[0];
    const faultState = fuse ? { value: fuse.amps, source: "inferred", why: STRINGS.fuse(fuse.ref) }
      : { value: 0, source: "default", why: STRINGS.noFault };
    const faultRow = h("label", { class: "row" }, h("span", { class: "lbl" }, STRINGS.fault),
      field(form, { type: "number", path: ["currents", i, "fault_amps"], state: faultState, min: 0,
        errorPath: P.cur(i, ".fault_amps") }));
    return h("div", { class: "case-detail" },
      h("div", { class: "case-head" }, h("strong", {}, c.name), h("span", { class: "muted" }, `  ${c.net}`),
        h("span", { class: "spacer" }),
        h("button", { type: "button", class: "x", onclick: () => {
          cases().splice(i, 1);
          st.selected = null;
          stop();
          form.touch();
          form.viewer.clearMarks();
          draw();
        } }, STRINGS.delCase)),
      h("div", { class: "btns" },
        h("button", { type: "button", id: "pick-pads", class: st.mode === "pad" ? "on" : "", onclick: () => setMode("pad") },
          st.mode === "pad" ? STRINGS.pickDone : STRINGS.pickPads),
        h("button", { type: "button", id: "pick-free", class: st.mode === "free" ? "on" : "", onclick: () => setMode("free") },
          STRINGS.freePoint)),
      h("div", { class: "msg", id: "pick-msg" }, st.msg),
      h("table", { class: "grid inj" }, h("tbody", {}, rows)),
      h("div", { class: "sumrow" }, sum), faultRow);
  }

  let listBox;
  function listItem(i) {
    const c = cases()[i];
    const node = listBox && listBox.children[i];
    if (!node || !c) return;
    node.className = "case-item" + (i === st.selected ? " sel" : "") +
      (!c.injections.length ? " empty" : sumOk(c) ? " ok" : " bad");
  }

  function draw(keepMsg) {
    form.resetConfirm();
    body.replaceChildren();
    listBox = h("div", { class: "case-list" }, cases().map((c, i) => {
      const item = h("div", { class: "case-item", "data-case": c.name, onclick: () => select(i) },
        h("span", { class: "dot" }), h("span", { class: "name" }, c.name), h("span", { class: "muted" }, c.net));
      return item;
    }));
    cases().forEach((_c, i) => listItem(i));
    body.append(
      cases().length ? listBox : h("p", { class: "muted" }, STRINGS.none),
      st.creating ? newCasePanel()
        : h("button", { type: "button", id: "case-new", onclick: () => { st.creating = true; draw(); } }, STRINGS.newCase));
    const c = current();
    if (c) body.append(detail(st.selected, c));
    marks();
    form.showErrors();
  }

  if (st.selected !== null && !current()) st.selected = null;
  if (st.selected !== null && st.mode) form.viewer.setPicker(pick);
  draw();
}
