<script lang="ts">
  import { onMount, untrack } from "svelte";
  import * as api from "./api/client";
  import type { BoardDrawing } from "./board/drawing";
  import type { SvgBoard } from "./board/svg";
  import type { NetSelect, PadClick } from "./board/types";
  import BoardView from "./components/BoardView.svelte";
  import BugReportDialog from "./components/BugReportDialog.svelte";
  import CompareBar from "./components/compare/CompareBar.svelte";
  import CompareInspector from "./components/compare/CompareInspector.svelte";
  import CompareList from "./components/compare/CompareList.svelte";
  import Inspector from "./components/Inspector.svelte";
  import LayerPanel from "./components/LayerPanel.svelte";
  import ResistanceTool from "./components/ResistanceTool.svelte";
  import ProjectPicker from "./components/ProjectPicker.svelte";
  import FindingInspector from "./components/review/FindingInspector.svelte";
  import MapBar from "./components/review/MapBar.svelte";
  import MapLegend from "./components/review/MapLegend.svelte";
  import ProbeInspector from "./components/probe/ProbeInspector.svelte";
  import ReviewList from "./components/review/ReviewList.svelte";
  import RunBar from "./components/review/RunBar.svelte";
  import SecondBoard from "./components/SecondBoard.svelte";
  import SetupPanel from "./components/settings/SetupPanel.svelte";
  import Steps, { type Step } from "./components/Steps.svelte";
  import TopBar from "./components/TopBar.svelte";
  import { runName } from "./compare/logic";
  import { compare } from "./compare/store.svelte";
  import { probe } from "./probe/store.svelte";
  import { groupStatus, mapLabel } from "./review/logic";
  import { review } from "./review/store.svelte";
  import type { Pair } from "./scales/logic";
  import { scales } from "./scales/store.svelte";
  import { settings } from "./settings/store.svelte";
  import "./settings/setup.css";

  const STRINGS = {
    loading: "Loading…",
    reloading: "Reloading…",
    loadError: "Could not load the board",
    noProject: "No project open",
    stats: (b: api.Board) => `${b.layers.length} layers · ${b.pads.length} pads · ${b.vias.length} vias`,
    before: "A · Before",
    now: "B · Now",
    paneA: "A",
    paneB: "B",
    sharedScale: "Both views share one colour scale: the wider range of the two maps.",
    ownScales: "Different quantities: each view has its own colour scale.",
    leave: "The settings have unsaved changes. Discard them?",
  };

  let version = $state("");
  let commit = $state<string | null>(null);
  let project = $state.raw<api.ProjectId | null>(null);
  let board = $state.raw<api.Board | null>(null);
  let keepView = $state(false);
  let status = $state(STRINGS.loading);
  let reloading = $state(false);
  let step = $state<Step>("Setup");
  let pickerOpen = $state(false);
  let drawing = $state.raw<SvgBoard | null>(null);
  let second = $state.raw<SvgBoard | null>(null);
  let net = $state<number | null>(null);
  let pad = $state.raw<api.Pad | null>(null);
  let bugDialog: BugReportDialog;

  $effect(() => {
    document.title = project ? `Cuprum · ${project.name}` : "Cuprum";
  });

  $effect(() => {
    if (!drawing) return;
    window.cuprum = { viewer: drawing };
    const d: BoardDrawing = drawing;
    settings.drawing = d;
    review.drawing = d;
    compare.drawing = d;
    const onNet = (e: CustomEvent<NetSelect>) => {
      net = e.detail.net;
      pad = null;
    };
    const onPad = (e: CustomEvent<PadClick>) => (pad = e.detail.padData ?? null);
    const onBoard = () => {
      // drawn again: the selected pad is the one of the new board
      net = d.selectedNet;
      pad = d.board?.pads.find((p) => p.id === pad?.id && p.net === net) ?? null;
    };
    d.addEventListener("net-select", onNet);
    d.addEventListener("pad-click", onPad);
    d.addEventListener("board", onBoard);
    return () => {
      d.removeEventListener("net-select", onNet);
      d.removeEventListener("pad-click", onPad);
      d.removeEventListener("board", onBoard);
    };
  });

  function show(next: api.Board, keep: boolean) {
    keepView = keep;
    board = next;
    status = STRINGS.stats(next);
    // unsaved changes stay; saving them later finds a file that changed
    if (!settings.dirty) void settings.load();
  }

  review.onboard = async () => show(await api.getBoard(), true);

  function toSetup(tab: number) {
    step = "Setup";
    settings.tab = tab;
  }

  async function runWhatIf() {
    step = "Review";
    await review.start(true);
  }

  // the board's run beside the what-if one on show
  function compareWhatIf() {
    compare.beforeId = review.realRun;
    compare.afterId = review.run!.id;
    compare.split = true;
    step = "Compare";
  }

  // what the checks lack follows the saved settings
  $effect(() => {
    if (settings.config) untrack(() => void review.refreshPlan().then(() => review.refreshState()));
  });

  // asked at each visit of the step
  $effect(() => {
    if (step === "Review" && board) untrack(() => void review.checkKicad());
  });

  // the runs to compare, again after each one that ends
  $effect(() => {
    if (step !== "Compare" || !project) return;
    void review.run?.id;
    untrack(() => void compare.load());
  });

  const split = $derived(step === "Review" ? review.split : step === "Compare" && compare.split && !!compare.result);
  const secondDrawing = $derived(split ? second : null);

  // the maps under the two views, and the scales they are drawn with
  const legend = $derived.by(() => {
    let pair: Pair;
    let names: string[];
    if (step === "Review") {
      pair = review.views;
      names = review.split ? [STRINGS.paneA, STRINGS.paneB] : [""];
    } else if (split) {
      pair = compare.views;
      names = [STRINGS.before, STRINGS.now];
    } else return { bars: [], note: "" };
    const all = pair.bars.flatMap((bar, i) => (bar ? [{ title: names[i], bar }] : []));
    const two = all.length === 2;
    return {
      bars: two && pair.shared ? [{ title: "", bar: all[0].bar }] : all,
      note: !two ? "" : pair.shared ? STRINGS.sharedScale : STRINGS.ownScales,
    };
  });

  const paneName = (which: "before" | "after") => {
    if (step === "Compare") {
      const run = compare.result![which];
      return `${which === "before" ? STRINGS.before : STRINGS.now} · ${runName(run)}`;
    }
    const o = which === "before" ? review.chosenMap : review.secondMap;
    return `${which === "before" ? STRINGS.paneA : STRINGS.paneB}${o ? ` · ${mapLabel(o)}` : ""}`;
  };

  const reviewStatus = $derived.by(() => {
    if (review.running) return "running";
    const status = groupStatus(review.rows);
    return status === "notrun" ? "" : status;
  });

  const typing = (t: EventTarget | null) => t instanceof HTMLElement &&
    (t.isContentEditable || t.matches("textarea, select, input:not([type=checkbox]):not([type=radio]):not([type=range])"));

  // the keys of the Review step, while no field is being typed in
  function keys(e: KeyboardEvent) {
    if (step !== "Review" || pickerOpen || e.ctrlKey || e.metaKey || e.altKey || typing(e.target)) return;
    if (document.querySelector("dialog[open]")) return;
    const key = e.key.toLowerCase();
    if (key === "j" || key === "k") review.step(key === "j" ? 1 : -1);
    else if (key === "enter") {
      // buttons and links keep their own Enter
      if (e.target instanceof HTMLElement && e.target.closest("button, a, summary, input")) return;
      if (review.selected) review.select(review.selected, true);
    } else if (key === "a") review.reasonAsked++;
    else if (key === "s") {
      if (review.kicad && review.finding) void review.showInKicad(review.finding.finding.id);
    } else if (key === "p") {
      if (review.run) probe.active = !probe.active;
    } else if (key === "escape") {
      if (probe.active) probe.active = false;
      else review.select(null);
    }
    else if (/^[1-8]$/.test(key) && review.groups[+key - 1]) review.openGroup(review.groups[+key - 1]);
    else return;
    e.preventDefault();
  }

  async function load() {
    try {
      const state = await api.getState();
      version = state.version;
      commit = state.commit;
      project = state.project;
      if (project) scales.open(project.pro);
      if (!project) {
        status = STRINGS.noProject;
        pickerOpen = true;
        return;
      }
      show(await api.getBoard(), false);
      await review.init();
    } catch (e) {
      // without the token the server's message says what to do
      const unauthorized = e instanceof api.ApiError && e.status === 401;
      status = unauthorized ? e.message : `${STRINGS.loadError}: ${(e as Error).message}`;
    }
  }

  async function reload() {
    reloading = true;
    status = STRINGS.reloading;
    try {
      show(await api.reload(), true);
      await review.refresh();
    } catch (e) {
      status = `${STRINGS.loadError}: ${(e as Error).message}`;
    } finally {
      reloading = false;
    }
  }

  function opened(data: api.Opened) {
    project = data.project;
    scales.open(data.project.pro);
    probe.reset();
    step = "Setup";
    settings.reset();
    review.reset();
    compare.reset();
    show(data.board, false);
    void review.init();
  }

  onMount(() => void load());
</script>

<svelte:window onbeforeunload={(e) => { if (settings.dirty) e.preventDefault(); }} onkeydown={keys}
  onfocus={() => void review.refreshState()} />

<div class="app">
  <TopBar {version} {commit} {project} {status} canReload={!!board && !reloading}
    onopen={() => (pickerOpen = true)} onreload={reload} onbug={() => bugDialog.show(!!board)}>
    {#snippet run()}
      {#if board}<div class="run-slot" inert={pickerOpen}><RunBar onsetup={toSetup} /></div>{/if}
    {/snippet}
  </TopBar>
  <div class="body">
    <div class="work" inert={pickerOpen}>
      <Steps bind:step missing={settings.config ? settings.missing : null} review={reviewStatus} />
      <main class={{ "setup-step": step === "Setup", tree: step === "Setup" && settings.tab === 0, "review-step": step === "Review",
        "compare-step": step === "Compare" }}>
        {#if step === "Review"}
          <ReviewList {drawing} onsetup={toSetup} />
          <MapBar {drawing} second={secondDrawing} {board} oncompare={compareWhatIf} />
        {:else if step === "Compare"}
          <CompareBar {drawing} second={secondDrawing} {board} />
        {/if}
        <div class={["boards", { split }]}>
          <div class="board">
            <BoardView {board} {keepView} bind:instance={drawing} />
            <LayerPanel {drawing}>
              {#if drawing}<ResistanceTool {drawing} />{/if}
            </LayerPanel>
            {#if split}<span class="pane-name">{paneName("before")}</span>{/if}
          </div>
          {#if split}
            <SecondBoard primary={drawing} {board} label={paneName("after")} bind:instance={second} />
          {/if}
        </div>
        {#if step === "Setup"}
          <SetupPanel {board} onrunwhatif={runWhatIf} />
        {:else}
          <MapLegend bars={legend.bars} note={legend.note} />
          {#if step === "Compare"}<CompareList />{/if}
        {/if}
      </main>
      {#if step === "Review" && (probe.active || (probe.pins.length > 0 && !review.finding && net === null))}
        <ProbeInspector />
      {:else if step === "Review" && review.finding}
        <FindingInspector />
      {:else if step === "Compare" && compare.result}
        <CompareInspector />
      {:else}
        <Inspector {board} {net} {pad} tree={step === "Setup" && settings.tab === 0 && settings.treeSel !== null} />
      {/if}
    </div>
    <ProjectPicker visible={pickerOpen} hasProject={!!board} onopened={opened}
      beforeopen={() => !settings.dirty || window.confirm(STRINGS.leave)} onclose={() => (pickerOpen = false)} />
  </div>
</div>
<BugReportDialog bind:this={bugDialog} />

<style>
  .app { height: 100%; display: flex; flex-direction: column; }
  .body { flex: 1; min-height: 0; position: relative; }
  .work { height: 100%; display: grid; grid-template-columns: 190px minmax(0, 1fr) clamp(300px, 24vw, 380px);
    grid-template-rows: minmax(0, 1fr); }
  .work > :global(nav) { border-right: 1px solid var(--line); }
  main { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .boards { flex: 1; display: flex; min-width: 0; min-height: 0; }
  .boards > :global(.board) { flex: 1; position: relative; min-width: 0; min-height: 0; }
  .boards > :global(.second) { border-left: 2px solid var(--line); }
  .boards :global(.pane-name) { position: absolute; left: 8px; bottom: 8px; right: 8px; width: fit-content; max-width: calc(100% - 16px);
    padding: 2px 8px; background: var(--panel); border: 1px solid var(--line); border-radius: 4px; font-size: 12px;
    pointer-events: none; overflow-wrap: anywhere; }
  /* Setup: the forms need room, beside the board; below 1200 px under it */
  main.setup-step { display: grid; grid-template-columns: minmax(0, 1fr) minmax(420px, 46%); grid-template-rows: minmax(0, 1fr); }
  main > :global(.setup) { border-left: 1px solid var(--line); }
  /* the graph of the power tree has four columns */
  main.setup-step.tree { grid-template-columns: minmax(0, 1fr) minmax(420px, 62%); }
  @media (max-width: 1199px) {
    main.setup-step, main.setup-step.tree { grid-template-columns: minmax(0, 1fr); grid-template-rows: minmax(220px, 45%) minmax(0, 1fr); }
    main > :global(.setup) { border-left: 0; border-top: 1px solid var(--line); }
  }
  .run-slot { display: contents; }
  /* Review: the lists beside the board, its map over and its legend under it */
  main.review-step { display: grid; grid-template-columns: minmax(240px, 34%) minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr) auto; }
  main.review-step > :global(.review-list) { grid-column: 1; grid-row: 1 / 4; }
  main.review-step > :global(.mapbar) { grid-column: 2; grid-row: 1; }
  main.review-step > .boards { grid-column: 2; grid-row: 2; }
  main.review-step > :global(#colorbar) { grid-column: 2; grid-row: 3; }
  /* Compare: the runs over the board, the findings under it */
  main.compare-step { display: grid; grid-template-columns: minmax(0, 1fr); grid-template-rows: auto minmax(0, 3fr) auto minmax(0, 2fr); }
  @media (max-width: 1199px) {
    .boards.split { flex-direction: column; }
    .boards.split > :global(.second) { border-left: 0; border-top: 2px solid var(--line); }
  }
  /* narrow windows: the steps become a row and the inspector drops below the board */
  @media (max-width: 899px) {
    .body { overflow: auto; }
    .work { height: auto; min-height: 100%; grid-template-columns: minmax(0, 1fr); grid-template-rows: auto auto auto; align-content: start; }
    .work > :global(nav) { flex-direction: row; flex-wrap: wrap; border-right: 0; border-bottom: 1px solid var(--line); }
    .work > :global(aside) { border-left: 0; border-top: 1px solid var(--line); }
    .boards { flex: none; height: 60vh; min-height: 320px; }
    .boards.split { height: 100vh; }
    main.compare-step { grid-template-rows: auto auto auto auto; }
    main.compare-step > :global(.compare-list) { overflow: visible; }
    main.setup-step, main.setup-step.tree { grid-template-rows: 60vh auto; }
    main > :global(.setup #tab-body) { overflow: visible; }
    main.review-step { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto auto auto auto; }
    main.review-step > :global(.review-list) { grid-column: 1; grid-row: 4; overflow: visible; border-right: 0;
      border-top: 1px solid var(--line); }
    main.review-step > :global(.mapbar), main.review-step > .boards, main.review-step > :global(#colorbar) { grid-column: 1; }
    main.review-step > .boards { grid-row: 2; }
    main.review-step > :global(#colorbar) { grid-row: 3; }
  }
</style>
