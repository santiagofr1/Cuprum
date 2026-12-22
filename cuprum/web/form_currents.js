// Currents tab: DC current cases. Each case injects current at pads of one net; the sum must be 0.
import { field, h, markProposed, P, ring, setSource } from "./form_common.js";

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
  padHint: "Click a pad of net %NET% to add or remove it (Esc to finish).",
  freeHint: "Click on copper of net %NET% (Esc to finish).",
  wrongNet: (pad, net, want) => `Pad ${pad} is on net "${net}", not "${want}". Ignored.`,
  notPad: "There is no pad there. Click a pad.",
  wrongCopper: (net, want) => `That copper belongs to "${net || "no net"}", not "${want}". Ignored.`,
  removed: (pad) => `Pad ${pad} removed from the case.`,
  total: "Total current (A)",
  totalHint: "Split in equal parts among the parts on each side; every value stays editable.",
  propose: "Propose pads",
  proposed: "Yellow rings are proposed pads: check them, then confirm or save.",
  others: (n) => `Other pads of the net (${n})`,
  needName: "Enter a name and choose a net.",
  dupName: "A case with that name already exists.",
  noFault: "no fuse: not checked",
  fuse: (ref) => `fuse ${ref}`,
};

export function renderCurrents(form, body) {
  const st = form.cur || (form.cur = { selected: null, mode: null, msg: "", creating: false, dirs: new Map(),
    proposed: new Map(), totals: new Map(), others: false });     // proposed: point -> why; totals: case name -> A
  const cases = () => form.draft.currents || (form.draft.currents = []);
  const current = () => cases()[st.selected];
  const netName = (code) => form.viewer.board.nets.find((n) => n.code === code)?.name;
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

  // points that are edited are no longer proposed
  const unmark = (c) => form.unmark(["currents", cases().indexOf(c), "injections"]);

  // the first point of a case is an entry, the following ones exits
  function addPoint(c, inj, d = c.injections.length ? -1 : 1) {
    unmark(c);
    st.dirs.set(dirKey(c, inj), d);
    c.injections.push(inj);
    spread(c);
  }

  function removePoint(c, j) {
    unmark(c);
    st.proposed.delete(dirKey(c, c.injections[j]));
    c.injections.splice(j, 1);
    spread(c);
  }

  function forget(c) {
    for (const map of [st.dirs, st.proposed]) for (const k of map.keys()) if (k.startsWith(`${c.name}|`)) map.delete(k);
    st.totals.delete(c.name);
  }

  const proposalFor = (net) => (form.config.pad_proposals || {})[net] || [];

  function propose(c) {
    for (const p of proposalFor(c.net)) {
      const inj = { pad: p.pad, amps: 0 };
      addPoint(c, inj, p.dir);
      st.proposed.set(dirKey(c, inj), p.why);
    }
  }

  // a total typed for the case: each side takes it, in equal parts per part (and per pad within a part)
  function spread(c) {
    const total = st.totals.get(c.name);
    if (total === undefined) return;
    for (const side of [1, -1]) {
      const parts = new Map();
      for (const inj of c.injections.filter((x) => dir(c, x) === side)) {
        const part = inj.pad ? inj.pad.slice(0, inj.pad.lastIndexOf(".")) : dirKey(c, inj);
        parts.set(part, [...(parts.get(part) || []), inj]);
      }
      for (const pads of parts.values()) {
        for (const inj of pads) {
          st.dirs.set(dirKey(c, inj), side);
          inj.amps = side * (total / parts.size / pads.length);
        }
      }
    }
  }

  function pick(info) {
    const c = current();
    if (!c) return;
    st.msg = "";
    if (st.mode === "pad") {
      if (info.kind !== "pad") st.msg = STRINGS.notPad;
      else if (info.netName !== c.net) st.msg = STRINGS.wrongNet(info.pad, info.netName, c.net);
      else if (c.injections.some((i) => i.pad === info.pad)) {
        removePoint(c, c.injections.findIndex((i) => i.pad === info.pad));
        st.msg = STRINGS.removed(info.pad);
      } else addPoint(c, { pad: info.pad, amps: 0 });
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
      const made = { name: nm, net, injections: [] };
      forget(made);
      cases().push(made);
      propose(made);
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
    const shown = []; // per row: redraws amps, direction and ring after the total changes
    const totalOf = () => st.totals.get(c.name) ??
      Math.max(...[1, -1].map((s) => c.injections.reduce((a, x) => a + Math.max(0, s * x.amps), 0)));
    const rows = c.injections.map((inj, j) => {
      const label = inj.pad ? inj.pad : `(${inj.x}; ${inj.y}) ${inj.layer}`;
      const amps = h("input", { type: "number", class: "num", min: 0, step: "any", value: fmt(Math.abs(inj.amps)) });
      const key = dirKey(c, inj), why = st.proposed.get(key);
      const box = ring(amps, why ? { source: "inferred", why } : { source: "declared", why: "" }, P.inj(i, j, ".amps"));
      markProposed(box, form, ["currents", i, "injections"]);
      const confirm = () => { st.proposed.delete(key); unmark(c); setSource(box, "declared", "edited"); };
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
      amps.addEventListener("input", () => {
        st.totals.delete(c.name); // a value typed by hand is kept: the total no longer splits
        confirm();
        apply(dir(c, inj));
        total.value = fmt(totalOf());
      });
      btn.addEventListener("click", () => {
        confirm();
        apply(-dir(c, inj));
        if (st.totals.has(c.name)) { spread(c); shown.forEach((f) => f()); update(); }
      });
      showDir();
      shown.push(() => { amps.value = fmt(Math.abs(inj.amps)); showDir(); });
      const where = inj.pad ? form.padById(inj.pad) : inj;
      return h("tr", { "data-path": P.inj(i, j) },
        h("td", { class: "name pickable", "data-pad": inj.pad || "", onclick: () => where && form.viewer.zoomTo(where.x, where.y, 14) }, label),
        h("td", {}, box), h("td", {}, btn),
        h("td", {}, h("button", { type: "button", class: "x", title: STRINGS.remove, onclick: () => {
          removePoint(c, j);
          form.touch();
          draw(true);
        } }, "×")));
    });
    refreshSum();
    const total = h("input", { type: "number", id: "case-total", class: "num", min: 0, step: "any",
      value: c.injections.some((x) => x.amps) || st.totals.has(c.name) ? fmt(totalOf()) : "", placeholder: "—" });
    total.addEventListener("input", () => {
      const t = total.value.trim();
      unmark(c);
      if (t === "") st.totals.delete(c.name); else st.totals.set(c.name, Math.abs(Number(t) || 0));
      spread(c);
      shown.forEach((f) => f());
      update();
    });
    const proposed = c.injections.filter((x) => st.proposed.has(dirKey(c, x)));
    if (proposed.length) {
      form.onConfirm(() => { for (const x of proposed) st.proposed.delete(dirKey(c, x)); });
    }
    if (c.proposed?.includes("injections")) form.onConfirm(() => unmark(c));
    const used = new Set(c.injections.map((x) => x.pad));
    const free = [...new Set(form.viewer.board.pads.filter((p) => !used.has(p.id) && netName(p.net) === c.net).map((p) => p.id))]
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    const others = h("details", { id: "other-pads", open: st.others }, h("summary", {}, STRINGS.others(free.length)),
      h("div", { class: "pad-list" }, free.map((id) => h("label", {}, h("input", { type: "checkbox", "data-add": id, onchange: () => {
        addPoint(c, { pad: id, amps: 0 });
        form.touch();
        draw(true);
      } }), id))));
    others.addEventListener("toggle", () => { st.others = others.open; });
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
          forget(c);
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
          STRINGS.freePoint),
        !c.injections.length && proposalFor(c.net).length
          ? h("button", { type: "button", id: "propose-pads", onclick: () => { propose(c); form.touch(); draw(); } }, STRINGS.propose) : []),
      h("div", { class: "msg", id: "pick-msg" }, st.msg),
      h("label", { class: "row" }, h("span", { class: "lbl" }, STRINGS.total), total),
      h("div", { class: "muted small" }, STRINGS.totalHint),
      proposed.length ? h("div", { class: "muted small", id: "proposed-note" }, STRINGS.proposed) : [],
      h("table", { class: "grid inj" }, h("tbody", {}, rows)), free.length ? others : [],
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
