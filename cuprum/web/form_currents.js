// Currents tab: DC current cases. Each case injects current at pads of one net; the sum must be 0.
import { field, h, P, ring } from "./form_common.js";

const STRINGS = {
  newCase: "New case",
  name: "Case name",
  net: "Net",
  searchNet: "Search net…",
  create: "Create",
  cancel: "Cancel",
  chosen: (net) => `Net: ${net}`,
  noChosen: "No net chosen",
  none: "No cases yet. Create one with \"New case\".",
  pickPads: "Pick pads",
  pickDone: "Done picking",
  freePoint: "Free point",
  remove: "Remove",
  delCase: "Delete case",
  fault: "Fault current (A)",
  scenario: "Scenario",
  scenarioHint: "Cases of one scenario happen at the same time: their copper losses add up and thermal runs once per scenario.",
  in: "in",
  out: "out",
  amps: "A",
  sum: "Sum",
  zeroSum: "enter the amps of each point",
  noPoints: "add points with Pick pads",
  padHint: "Click a pad of net %NET% (Esc to finish).",
  freeHint: "Click on copper of net %NET% (Esc to finish).",
  wrongNet: (pad, net, want) => `Pad ${pad} is on net "${net}", not "${want}". Ignored.`,
  notPad: "There is no pad there. Click a pad.",
  wrongCopper: (net, want) => `That copper belongs to "${net || "no net"}", not "${want}". Ignored.`,
  dup: (pad) => `Pad ${pad} is already in the case.`,
  needName: "Enter a name and choose a net.",
  dupName: "A case with that name already exists.",
  noFault: "no fuse: not checked",
  fuse: (ref) => `fuse ${ref}`,
};

export function renderCurrents(form, body) {
  const st = form.cur || (form.cur = { selected: null, mode: null, msg: "", creating: false, dirs: new Map() });
  const cases = () => form.draft.currents || (form.draft.currents = []);
  const current = () => cases()[st.selected];
  const sumOf = (c) => c.injections.reduce((a, i) => a + i.amps, 0);
  const sumState = (c) => (c.injections.every((i) => !i.amps) ? "warn" : Math.abs(sumOf(c)) < 1e-6 ? "ok" : "bad");
  // direction of a point (1 in, -1 out): the sign of its amps; zero has none, so it is remembered here (across saves)
  const dirKey = (c, inj) => `${c.name}|${inj.pad || `${inj.x},${inj.y},${inj.layer}`}`;
  const dir = (c, inj) => (inj.amps ? Math.sign(inj.amps) : st.dirs.get(dirKey(c, inj)) ?? 1);
  const fmt = (v) => String(Math.round(v * 1e6) / 1e6);

  const stop = () => { st.mode = null; form.viewer.setPicker(null); };
  form.onLeave = () => { stop(); form.viewer.clearMarks(); };

  function marks() {
    const v = form.viewer;
    v.clearMarks();
    const c = current();
    if (!c) return;
    c.injections.forEach((inj, j) => {
      const p = inj.pad ? form.padById(inj.pad) : inj;
      if (p) v.mark(`inj-${j}`, p.x, p.y, dir(c, inj) > 0 ? "in" : "out", 2);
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

  // the first point of a case is an entry, the following ones exits
  function addPoint(c, inj) {
    st.dirs.set(dirKey(c, inj), c.injections.length ? -1 : 1);
    c.injections.push(inj);
  }

  function pick(info) {
    const c = current();
    if (!c) return;
    st.msg = "";
    if (st.mode === "pad") {
      if (info.kind !== "pad") st.msg = STRINGS.notPad;
      else if (info.netName !== c.net) st.msg = STRINGS.wrongNet(info.pad, info.netName, c.net);
      else if (c.injections.some((i) => i.pad === info.pad)) st.msg = STRINGS.dup(info.pad);
      else addPoint(c, { pad: info.pad, amps: 0 });
    } else if (st.mode === "free") {
      if (info.kind === "none" || info.netName !== c.net) st.msg = STRINGS.wrongCopper(info.netName, c.net);
      else addPoint(c, { x: info.x, y: info.y, layer: info.layer, amps: 0 });
    }
    form.touch();
    draw(true);
  }

  function setMode(mode) {
    if (st.mode === mode) { stop(); st.msg = ""; } else {
      st.mode = mode;
      st.msg = (mode === "pad" ? STRINGS.padHint : STRINGS.freeHint).replace("%NET%", `"${current().net}"`);
      form.viewer.setPicker(pick);
    }
    draw();
  }
  form.onEscape = () => { if (st.mode) { stop(); st.msg = ""; draw(); } };

  function newCasePanel() {
    let chosen = null; // the net picked by the user; the highlight in the list is only the Enter target
    const name = h("input", { type: "text", id: "case-name", placeholder: STRINGS.name, class: "wide" });
    const search = h("input", { type: "search", placeholder: STRINGS.searchNet, class: "wide" });
    const names = form.config.nets.map((n) => n.name).filter((n) => !n.startsWith("unconnected-"));
    const list = h("select", { size: 6, class: "wide" });
    const chosenLine = h("div", { id: "case-net-chosen", class: "muted small" });
    const err = h("div", { class: "msg err" });
    const showChosen = () => { chosenLine.textContent = chosen ? STRINGS.chosen(chosen) : STRINGS.noChosen; };
    const choose = (net) => {
      chosen = net;
      search.value = net; // set from code: the list stays as filtered
      list.value = net;
      err.textContent = "";
      showChosen();
    };
    const fill = () => {
      const t = search.value.trim().toLowerCase();
      list.replaceChildren(...names.filter((n) => n.toLowerCase().includes(t)).map((n) => h("option", { value: n }, n)));
      list.selectedIndex = t && list.options.length ? 0 : -1;
    };
    const freeName = (net) => {
      const base = net.replace(/^\//, "");
      let nm = base;
      for (let k = 2; cases().some((c) => c.name === nm); k++) nm = `${base} ${k}`;
      return nm;
    };
    const create = () => {
      const nm = name.value.trim(), net = chosen || (list.options.length === 1 ? list.options[0].value : null);
      if (!nm || !net) { err.textContent = STRINGS.needName; return; }
      if (cases().some((c) => c.name === nm)) { err.textContent = STRINGS.dupName; return; }
      cases().push({ name: nm, net, injections: [] });
      st.creating = false;
      form.touch();
      select(cases().length - 1);
    };
    const enter = (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      const o = list.options[Math.max(list.selectedIndex, 0)];
      if (o) choose(o.value);
    };
    search.addEventListener("input", () => { chosen = null; fill(); showChosen(); });
    search.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return enter(e);
      e.preventDefault();
      const k = list.selectedIndex + (e.key === "ArrowDown" ? 1 : -1);
      if (list.options.length) list.selectedIndex = Math.min(Math.max(k, 0), list.options.length - 1);
    });
    list.addEventListener("keydown", enter);
    list.addEventListener("click", (e) => { if (e.target.tagName === "OPTION") choose(e.target.value); });
    list.addEventListener("dblclick", (e) => {
      if (e.target.tagName !== "OPTION") return;
      choose(e.target.value);
      if (!name.value.trim()) name.value = freeName(chosen);
      create();
    });
    name.addEventListener("keydown", (e) => { if (e.key === "Enter") create(); });
    fill();
    showChosen();
    return h("div", { class: "panel-box" }, name, search, list, chosenLine, err,
      h("div", { class: "btns" },
        h("button", { type: "button", class: "primary", id: "case-create", onclick: create }, STRINGS.create),
        h("button", { type: "button", onclick: () => { st.creating = false; draw(); } }, STRINGS.cancel)));
  }

  // the scenario of a case: free text, plus a chip for every scenario already in use
  function scenarioEditor(i, c) {
    const input = h("input", { type: "text", id: "scenario", class: "scenario", placeholder: "main", value: c.scenario || "main" });
    const chips = h("div", { class: "chips" });
    const set = (text) => {
      const t = text.trim();
      if (!t || t === "main") delete c.scenario; else c.scenario = t;
      form.touch();
    };
    const refresh = () => {
      const all = new Set([...(form.config.scenarios || []), ...cases().map((x) => x.scenario || "main"), "main"]);
      chips.replaceChildren(...[...all].map((n) => h("button", { type: "button", class: "chip" + (n === (c.scenario || "main") ? " on" : ""),
        "data-scenario": n, onmousedown: (e) => e.preventDefault(), // keeps the focus: a blur would redraw the chips under the pointer
        onclick: () => { set(n); input.value = n; refresh(); } }, n)));
      scenarioTag(i);
    };
    let entering = false;
    input.addEventListener("focus", () => { entering = true; input.select(); });
    input.addEventListener("mouseup", (e) => { if (entering) e.preventDefault(); entering = false; }); // the first click keeps all selected
    input.addEventListener("keydown", () => { entering = false; });
    input.addEventListener("input", () => set(input.value));
    input.addEventListener("change", refresh);
    input.addEventListener("blur", () => { entering = false; input.value = c.scenario || "main"; });
    refresh();
    return h("div", { class: "scenario-box" },
      h("label", { class: "scenario-row", "data-path": P.cur(i, ".scenario") }, h("span", { class: "muted" }, STRINGS.scenario), input), chips);
  }

  function detail(i, c) {
    const sum = h("span", { class: "sum" });
    const refreshSum = () => {
      const state = sumState(c);
      const hint = state !== "warn" ? "" : ` · ${c.injections.length ? STRINGS.zeroSum : STRINGS.noPoints}`;
      sum.textContent = `${STRINGS.sum}: ${fmt(sumOf(c))} ${STRINGS.amps}${hint}`;
      sum.className = `sum ${state}`;
      sum.dataset.path = P.cur(i, ".injections");
      sum.dataset.value = String(sumOf(c));
    };
    const update = () => { refreshSum(); form.touch(); marks(); listItem(i); };
    const rows = c.injections.map((inj, j) => {
      const label = inj.pad ? inj.pad : `(${inj.x}; ${inj.y}) ${inj.layer}`;
      const amps = h("input", { type: "number", class: "num", min: 0, step: "any", value: String(Math.abs(inj.amps)) });
      const btn = h("button", { type: "button", "data-dir": "" });
      const showDir = () => {
        const d = dir(c, inj) > 0 ? "in" : "out";
        btn.textContent = STRINGS[d];
        btn.className = `dir ${d}`;
      };
      const apply = (d) => {
        st.dirs.set(dirKey(c, inj), d);
        inj.amps = d * Math.abs(Number(amps.value) || 0);
        showDir();
        update();
      };
      amps.addEventListener("input", () => apply(dir(c, inj)));
      btn.addEventListener("click", () => apply(-dir(c, inj)));
      showDir();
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
    const scenario = scenarioEditor(i, c);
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
      scenario, h("div", { class: "muted small" }, STRINGS.scenarioHint),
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
      ` ${c.injections.length ? sumState(c) : "empty"}`;
  }

  function scenarioTag(i) {
    const c = cases()[i];
    const node = listBox && listBox.children[i];
    if (!node || !c) return;
    node.querySelector(".scen")?.remove();
    if (c.scenario && c.scenario !== "main") node.append(h("span", { class: "muted scen" }, c.scenario));
  }

  function draw(keepMsg) {
    form.resetConfirm();
    body.replaceChildren();
    listBox = h("div", { class: "case-list" }, cases().map((c, i) => {
      return h("div", { class: "case-item", "data-case": c.name, onclick: () => select(i) },
        h("span", { class: "dot" }), h("span", { class: "name" }, c.name), h("span", { class: "muted" }, c.net));
    }));
    cases().forEach((_c, i) => { listItem(i); scenarioTag(i); });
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
