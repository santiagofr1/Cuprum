<script lang="ts">
  // The report of a run: the Review step read only, every group one under the other, with the board beside them.
  import { onMount, tick, untrack } from "svelte";
  import { SvelteSet } from "svelte/reactivity";
  import { putMap } from "../board/split";
  import type { SvgBoard } from "../board/svg";
  import BoardView from "../components/BoardView.svelte";
  import LayerPanel from "../components/LayerPanel.svelte";
  import FindingItem from "../components/review/FindingItem.svelte";
  import GroupTables from "../components/review/GroupTables.svelte";
  import StatusRing from "../components/review/StatusRing.svelte";
  import WhatIfBanner from "../components/review/WhatIfBanner.svelte";
  import { groupStatus, groupSummary, numbered, rowsOf, STATUSES, type Finding, type Row } from "../review/logic";
  import CheckBlock from "./CheckBlock.svelte";
  import type { ReportData } from "./data";
  import { bySource, inputRows, showValue } from "./inputs";
  import { Thumbs } from "./thumbs";

  const STRINGS = {
    title: "Cuprum report",
    whatIf: "What-if",
    whatIfTitle: "What-if stackup: these results are not of the board as it is. Changed:",
    meta: (started: string, generated: string, version: string, commit: string, elapsed: number) =>
      `Run ${started} · report ${generated} · Cuprum ${version} (${commit}) · ${elapsed} s`,
    status: { fail: "fail", warn: "warn", pass: "pass", info: "info", skipped: "skipped", notrun: "not run" } as Record<string, string>,
    filterTip: "Show or hide these checks",
    sources: "Inputs by source",
    expandAll: "Expand all",
    collapseAll: "Collapse all",
    ran: (n: number) => `Checks that ran (${n})`,
    notRun: (n: number) => `Not run (${n})`,
    inputs: "Inputs",
    nValues: (n: number) => `${n} value${n === 1 ? "" : "s"}`,
    inputsNote: "Every value the checks used, with where it came from and why.",
    cols: ["Name", "Value", "Source", "Why"],
  };
  const GROUPS = ["Integrity", "Current", "Voltage", "Thermal", "Parts", "Switching", "EMC", "Assembly", "Mechanics", "Circuit", "Rules", "History"];
  const FILTERS: readonly string[] = STATUSES.slice(0, 4); // the others are the "Not run" section
  const MARK = { error: "fail", warning: "warn", info: "info" } as const;

  let { board, results, config, meta }: ReportData = $props();

  // the data of the page never changes
  const all = untrack(() => rowsOf(results.checks, results.checks));
  const known = [...new Set(all.map((r) => r.group))];
  const groups = [...GROUPS.filter((g) => known.includes(g)), ...known.filter((g) => !GROUPS.includes(g))];
  const ordered = groups.flatMap((g) => all.filter((r) => r.group === g));
  const ran = ordered.filter((r) => FILTERS.includes(r.status!));
  const left = ordered.filter((r) => !FILTERS.includes(r.status!));
  const sections = groups.map((group) => {
    const rows = ordered.filter((r) => r.group === group);
    return { group, rows, ran: rows.filter((r) => FILTERS.includes(r.status!)), numbered: numbered(rows) };
  }).filter((s) => s.ran.length);
  const inputs = untrack(() => inputRows(config));
  const inputGroups = [...new Set(inputs.map((r) => r.group))];
  const whatIf = untrack(() => results.what_if);
  const title = untrack(() => `${whatIf ? `${STRINGS.whatIf} · ` : ""}${STRINGS.title} · ${meta.project}`);

  let drawing = $state.raw<SvgBoard | null>(null);
  let main = $state.raw<HTMLElement>();
  let side = $state.raw<HTMLElement>();
  let host = $state.raw<HTMLElement>();
  const hidden = new SvelteSet<string>(); // statuses filtered out
  /** The check whose map is on the board, and which map. */
  let shown = $state<{ check: string; map: string } | null>(null);
  const thumbs = untrack(() => new Thumbs(board, () => host!));

  const count = (rows: Row[], s: string) => rows.filter((r) => r.status === s).length;

  function showMap(check: Row, id: string) {
    shown = id ? { check: check.id, map: id } : null;
    const d = drawing, o = check.overlays.find((x) => x.id === id);
    if (!d) return;
    if (!o) return d.clearOverlay("results");
    putMap(d, "results", o, `data:image/png;base64,${o.png_base64}`, 0.8);
    if (o.kind === "svg") {
      const [x0, y0, x1, y1] = o.bbox;
      d.zoomTo((x0 + x1) / 2, (y0 + y1) / 2, Math.max(x1 - x0, y1 - y0) * 2.5 + 4);
    } else d.fit();
  }

  function closed(check: Row) {
    if (shown?.check === check.id) showMap(check, "");
  }

  const bringBoard = () => side?.scrollIntoView({ block: "nearest" });

  function focus(f: Finding) {
    drawing?.showFinding(f.where, MARK[f.severity]);
    bringBoard();
  }

  function focusPart(ref: string) {
    drawing?.clearMarks();
    drawing?.clearSelection();
    drawing?.selectFootprint(ref);
    bringBoard();
  }

  function locate(at: { x: number; y: number; net: string; layer: string }, mark: "fail" | "warn" | "info") {
    drawing?.showFinding(at, mark);
    bringBoard();
  }

  // a finding of the schematic with nothing to show on the board; from the data, the drawing may not be there yet
  const offBoard = ({ where: w }: Finding) => "sheet" in w && typeof w.x !== "number" &&
    !board.footprints.some((f) => w.refs?.includes(f.ref)) && !board.nets.some((n) => n.name === w.net);

  const blocks = () => [...main!.querySelectorAll("details")];
  const openAll = (open: boolean) => { for (const d of blocks()) d.open = open; };

  function setFilter(status: string, on: boolean) {
    if (on) hidden.delete(status);
    else hidden.add(status);
    const check = ran.find((r) => r.id === shown?.check);
    if (check && hidden.has(check.status!)) showMap(check, "");
  }

  async function openHash() {
    const id = location.hash.slice(1);
    const target = id.startsWith("check-") ? document.getElementById(id) : null;
    if (!target) return;
    if (hidden.has(target.dataset.status!)) {
      setFilter(target.dataset.status!, true);
      await tick();
    }
    for (let d = target.closest("details"); d; d = d.parentElement!.closest("details")) d.open = true;
    target.scrollIntoView({ block: "start" });
  }

  let beforePrint: [HTMLDetailsElement, boolean][] | null = null; // how every block was before printing
  function print() {
    thumbs.drawAll();
    if (beforePrint) return;
    beforePrint = blocks().map((d) => [d, d.open]);
    openAll(true);
  }

  function printed() {
    for (const [d, open] of beforePrint ?? []) d.open = open;
    beforePrint = null;
  }

  onMount(() => {
    document.title = title;
    if (location.hash) history.scrollRestoration = "manual";
    void tick().then(openHash);
  });
</script>

<svelte:window onhashchange={openHash} onbeforeprint={print} onafterprint={printed} />

<header id="r-head">
  <h1>{meta.project}</h1>
  {#if whatIf}<div class="what-if-banner"><WhatIfBanner title={STRINGS.whatIfTitle} changes={whatIf.changes} /></div>{/if}
  <p class="meta muted">{STRINGS.meta(results.started.replace("T", " "), meta.generated, meta.version, meta.commit, results.elapsed_s)}</p>
  <div class="counts-line">
    {#each STATUSES as s (s)}
      {const text = $derived(`${(results.counts as Record<string, number>)[s] ?? 0} ${STRINGS.status[s]}`)}
      {#if FILTERS.includes(s)}
        <button type="button" class="badge {s}" data-filter={s} aria-pressed={!hidden.has(s)} title={STRINGS.filterTip}
          onclick={() => setFilter(s, hidden.has(s))}>{text}</button>
      {:else}<span class="badge {s}">{text}</span>{/if}
    {/each}
  </div>
  <div class="counts-line">
    <span class="muted">{STRINGS.sources}</span>
    {#each bySource(inputs) as [source, n] (source)}<span><span class="tag src-{source}">{source}</span> {n}</span>{/each}
  </div>
</header>

<div id="r-toolbar">
  <button type="button" id="r-expand" onclick={() => openAll(true)}>{STRINGS.expandAll}</button>
  <button type="button" id="r-collapse" onclick={() => openAll(false)}>{STRINGS.collapseAll}</button>
</div>

<div id="r-grid">
  <main id="r-main" bind:this={main}>
    <h2>{STRINGS.ran(ran.length)}</h2>
    {#each sections as s (s.group)}
      <details class={["group-block", { filtered: s.ran.every((r) => hidden.has(r.status!)) }]} open>
        <summary>
          <StatusRing status={groupStatus(s.ran)} /><span class="gname">{s.group}</span>
          {#each FILTERS.filter((f) => count(s.ran, f)) as f (f)}<span class="badge {f}">{count(s.ran, f)} {STRINGS.status[f]}</span>{/each}
        </summary>
        <div class="gbody">
          <p class="group-sum">{groupSummary(s.group, s.rows)}</p>
          <GroupTables group={s.group} rows={s.rows} onpart={focusPart} onvia={locate} />
        </div>
        {#each s.ran as row (row.id)}
          <CheckBlock {row} numbered={s.numbered.filter((x) => x.check.id === row.id)} {board} pictures={meta.static} {thumbs}
            chosen={shown?.check === row.id ? shown.map : ""} filtered={hidden.has(row.status!)} {offBoard} onfinding={focus}
            onopen={() => {
              history.replaceState(null, "", `#check-${row.id}`);
              if (row.overlays.length) showMap(row, row.overlays[0].id);
            }}
            onclose={() => closed(row)} onmap={(id) => showMap(row, id)} />
        {/each}
      </details>
    {/each}
    {#if left.length}
      <details id="r-notrun" class="section">
        <summary>{STRINGS.notRun(left.length)}</summary>
        {#each left as row (row.id)}
          <div class="nr-row" id="check-{row.id}">
            <div class="title">
              <StatusRing status={row.status} /><span>{row.group} · {row.title}</span>
              <span class="badge {row.status}">{STRINGS.status[row.status!]}</span>
            </div>
            <div class="reason muted">{row.summary}</div>
            {#each row.findings as f, i (i)}
              <FindingItem n={i + 1} finding={f} check={row.title} onclick={() => focus(f)} />
            {/each}
          </div>
        {/each}
      </details>
    {/if}
    <details id="r-inputs" class="section">
      <summary>{STRINGS.inputs}<span class="muted">{STRINGS.nValues(inputs.length)}</span></summary>
      <p class="muted">{STRINGS.inputsNote}</p>
      {#each inputGroups as group (group)}
        {const rows = $derived(inputs.filter((r) => r.group === group))}
        <details class="input-group">
          <summary>{group}<span class="muted">{STRINGS.nValues(rows.length)}</span></summary>
          <table class="inputs">
            <thead><tr>{#each STRINGS.cols as c (c)}<th>{c}</th>{/each}</tr></thead>
            <tbody>
              {#each rows as r, i (i)}
                <tr>
                  <td>{r.name}</td><td>{showValue(r.value)}</td>
                  <td><span class="tag src-{r.source}">{r.source}</span></td><td class="muted">{r.why}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </details>
      {/each}
    </details>
  </main>
  <div id="r-board" bind:this={side}>
    <BoardView {board} bind:instance={drawing} />
    <LayerPanel {drawing} />
  </div>
</div>
<div bind:this={host}></div>
