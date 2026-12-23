<script lang="ts">
  // One current case: its points with their amps and direction, the total, the scenario and the fault current.
  import { onMount } from "svelte";
  import type { Board } from "../../api/client";
  import {
    addPoint, dirKey, dirOf, fmt, forget, propose, removePoint, spread, sumOf, sumState, totalOf, unmarkPoints,
  } from "../../settings/currents";
  import { isProposed, P, type Case, type Injection, type State } from "../../settings/draft";
  import { keepValue } from "../../settings/inputs";
  import { settings } from "../../settings/store.svelte";
  import ProvenanceChip from "../ProvenanceChip.svelte";
  import Errors from "./Errors.svelte";
  import Field from "./Field.svelte";

  const STRINGS = {
    pickPads: "Pick pads",
    pickDone: "Done picking",
    freePoint: "Free point",
    remove: "Remove",
    delCase: "Delete case",
    fault: "Fault current (A)",
    scenario: "Scenario",
    scenarioHint: "Cases of one scenario happen at the same time: their copper losses add up and thermal runs once per scenario.",
    dirs: { in: "in", out: "out" },
    amps: "A",
    sum: "Sum",
    zeroSum: "enter the amps of each point",
    noPoints: "add points with Pick pads",
    padHint: (net: string) => `Click a pad of net "${net}" to add or remove it (Esc to finish).`,
    freeHint: (net: string) => `Click on copper of net "${net}" (Esc to finish).`,
    total: "Total current (A)",
    totalHint: "Split in equal parts among the parts on each side; every value stays editable.",
    propose: "Propose pads",
    proposed: "Yellow chips are proposed pads: check them, then confirm or save.",
    proposedMark: "proposed by an agent or an accepted suggestion: change it, or confirm it and save",
    others: (n: number) => `Other pads of the net (${n})`,
    noFault: "no fuse: not checked",
    fuse: (ref: string) => `fuse ${ref}`,
  };

  let { c, i, board, onsetmode, ondelete }: {
    c: Case;
    i: number;
    board: Board;
    onsetmode: (mode: "pad" | "free") => void;
    ondelete: () => void;
  } = $props();

  const st = $derived(settings.cur);
  const state = $derived(sumState(c));
  const hint = $derived(state !== "warn" ? "" : ` · ${c.injections.length ? STRINGS.zeroSum : STRINGS.noPoints}`);
  const pads = $derived(new Map(board.pads.map((p) => [p.id, p])));
  const netNames = $derived(new Map(board.nets.map((n) => [n.code, n.name])));
  const free = $derived.by(() => {
    const used = new Set(c.injections.map((x) => x.pad));
    return [...new Set(board.pads.filter((p) => !used.has(p.id) && netNames.get(p.net) === c.net).map((p) => p.id))]
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  });
  const proposals = $derived(settings.config!.pad_proposals[c.net] || []);
  const pointsProposed = $derived(c.injections.filter((x) => st.proposed.has(dirKey(c, x))));
  const total = $derived(c.injections.some((x) => x.amps) || st.totals.has(c.name) ? fmt(totalOf(st, c)) : "");
  const marked = $derived(isProposed(settings.draft, ["currents", i, "injections"]));

  const fault = $derived.by((): State => {
    const fuses = settings.config!.fuses as { ref: string; amps: number; nets: string[] }[];
    const fuse = fuses.filter((f) => f.nets.includes(c.net)).sort((a, b) => a.amps - b.amps)[0];
    return fuse ? { value: fuse.amps, source: "inferred", why: STRINGS.fuse(fuse.ref) }
      : { value: 0, source: "default", why: STRINGS.noFault };
  });

  const scenario = $derived(c.scenario || "main");
  const scenarios = $derived([...new Set([...settings.config!.scenarios,
    ...settings.draft.currents.map((x) => x.scenario || "main"), "main"])]);

  function setScenario(text: string) {
    const t = text.trim();
    if (!t || t === "main") delete c.scenario;
    else c.scenario = t;
  }

  function confirmPoint(inj: Injection) {
    st.proposed.delete(dirKey(c, inj));
    unmarkPoints(c);
  }

  function setAmps(inj: Injection, text: string) {
    st.totals.delete(c.name); // a value typed by hand is kept: the total no longer splits
    confirmPoint(inj);
    const d = dirOf(st, c, inj);
    st.dirs.set(dirKey(c, inj), d);
    inj.amps = d * Math.abs(Number(text) || 0);
  }

  function flip(inj: Injection) {
    confirmPoint(inj);
    const d = -dirOf(st, c, inj);
    st.dirs.set(dirKey(c, inj), d);
    inj.amps = d * Math.abs(inj.amps);
    if (st.totals.has(c.name)) spread(st, c);
  }

  function setTotal(text: string) {
    const t = text.trim();
    unmarkPoints(c);
    if (t === "") st.totals.delete(c.name);
    else st.totals.set(c.name, Math.abs(Number(t) || 0));
    spread(st, c);
  }

  function remove() {
    forget(st, c);
    ondelete();
  }

  const label = (inj: Injection) => inj.pad ? inj.pad : `(${inj.x}; ${inj.y}) ${inj.layer}`;

  function zoom(inj: Injection) {
    const where = inj.pad ? pads.get(inj.pad) : inj;
    if (where) settings.drawing?.zoomTo(where.x!, where.y!, 14);
  }

  onMount(() => {
    const confirm = () => {
      for (const x of c.injections) st.proposed.delete(dirKey(c, x));
      unmarkPoints(c);
    };
    settings.confirmers.add(confirm);
    return () => settings.confirmers.delete(confirm);
  });
</script>

<div class="case-detail">
  <div class="case-head">
    <strong>{c.name}</strong><span class="muted mono">{c.net}</span>
    <span class="spacer"></span>
    <button type="button" class="x del-case" onclick={remove}>{STRINGS.delCase}</button>
  </div>
  <div class="scenario-box">
    <label class="row" data-path={P.cur(i, ".scenario")}>
      <span class="muted">{STRINGS.scenario}</span>
      <input type="text" id="scenario" class="scenario" placeholder="main" {@attach keepValue(scenario)}
        onfocus={(e) => e.currentTarget.select()} oninput={(e) => setScenario(e.currentTarget.value)}
        onblur={(e) => (e.currentTarget.value = scenario)} />
    </label>
    <Errors path={P.cur(i, ".scenario")} />
    <div class="chips">
      {#each scenarios as n (n)}
        <button type="button" class={["chip", { on: n === scenario }]} aria-pressed={n === scenario} data-scenario={n}
          onmousedown={(e) => e.preventDefault()}
          onclick={(e) => {
            setScenario(n);
            e.currentTarget.closest(".scenario-box")!.querySelector("input")!.value = n;
          }}>{n}</button>
      {/each}
    </div>
  </div>
  <p class="muted small">{STRINGS.scenarioHint}</p>
  <div class="btns">
    <button type="button" id="pick-pads" class={{ on: st.mode === "pad" }} aria-pressed={st.mode === "pad"}
      onclick={() => onsetmode("pad")}>{st.mode === "pad" ? STRINGS.pickDone : STRINGS.pickPads}</button>
    <button type="button" id="pick-free" class={{ on: st.mode === "free" }} aria-pressed={st.mode === "free"}
      onclick={() => onsetmode("free")}>{STRINGS.freePoint}</button>
    {#if !c.injections.length && proposals.length}
      <button type="button" id="propose-pads" onclick={() => propose(st, c, proposals)}>{STRINGS.propose}</button>
    {/if}
  </div>
  <div class="msg" id="pick-msg" role="status">
    {st.msg || (st.mode === "pad" ? STRINGS.padHint(c.net) : st.mode === "free" ? STRINGS.freeHint(c.net) : "")}
  </div>
  <label class="row">
    <span class="lbl">{STRINGS.total}</span>
    <input type="number" id="case-total" class="num" min="0" step="any" placeholder="—" {@attach keepValue(total)}
      oninput={(e) => setTotal(e.currentTarget.value)} />
  </label>
  <p class="muted small">{STRINGS.totalHint}</p>
  {#if pointsProposed.length}<p class="muted small" id="proposed-note">{STRINGS.proposed}</p>{/if}
  <table class="grid inj">
    <tbody>
      {#each c.injections as inj, j (inj.pad ?? `${inj.x},${inj.y},${inj.layer},${j}`)}
        {const why = $derived(st.proposed.get(dirKey(c, inj)))}
        {const d = $derived(dirOf(st, c, inj) > 0 ? "in" : "out")}
        <tr data-path={P.inj(i, j)}>
          <td class="name">
            <button type="button" class="rowname pickable mono" data-pad={inj.pad || ""} onclick={() => zoom(inj)}>{label(inj)}</button>
            <Errors path={P.inj(i, j)} />
          </td>
          <td>
            <div class="field" data-path={P.inj(i, j, ".amps")}>
              <input type="number" class="num" min="0" step="any" aria-label="{STRINGS.amps} {label(inj)}"
                {@attach keepValue(fmt(Math.abs(inj.amps)))} oninput={(e) => setAmps(inj, e.currentTarget.value)} />
              <ProvenanceChip source={marked ? "proposed" : why ? "inferred" : "declared"}
                why={marked ? STRINGS.proposedMark : (why ?? "")} label={label(inj)} onconfirm={() => confirmPoint(inj)} />
              <Errors path={P.inj(i, j, ".amps")} />
            </div>
          </td>
          <td><button type="button" data-dir="" class="dir {d}" onclick={() => flip(inj)}>{STRINGS.dirs[d]}</button></td>
          <td><button type="button" class="x" onclick={() => removePoint(st, c, j)}>{STRINGS.remove}</button></td>
        </tr>
      {/each}
    </tbody>
  </table>
  {#if free.length}
    <details id="other-pads" open={st.others} ontoggle={(e) => (st.others = e.currentTarget.open)}>
      <summary>{STRINGS.others(free.length)}</summary>
      <div class="pad-list">
        {#each free as id (id)}
          <label><input type="checkbox" data-add={id} onchange={() => addPoint(st, c, { pad: id, amps: 0 })} />{id}</label>
        {/each}
      </div>
    </details>
  {/if}
  <div class="sumrow">
    <span class="sum {state}" data-path={P.cur(i, ".injections")} data-value={sumOf(c)}>{STRINGS.sum}: {fmt(sumOf(c))} {STRINGS.amps}{hint}</span>
    <Errors path={P.cur(i, ".injections")} />
  </div>
  <div class="row">
    <span class="lbl">{STRINGS.fault}</span>
    <Field table="TomlCurrentCase" key="fault_amps" label={STRINGS.fault} path={["currents", i, "fault_amps"]}
      state={fault} errorPath={P.cur(i, ".fault_amps")} />
  </div>
</div>
