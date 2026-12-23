<script lang="ts">
  import { onMount, untrack } from "svelte";
  import * as api from "./api/client";
  import type { BoardDrawing } from "./board/drawing";
  import type { SvgBoard } from "./board/svg";
  import type { NetSelect, PadClick } from "./board/types";
  import BoardView from "./components/BoardView.svelte";
  import BugReportDialog from "./components/BugReportDialog.svelte";
  import Inspector from "./components/Inspector.svelte";
  import LayerPanel from "./components/LayerPanel.svelte";
  import ProjectPicker from "./components/ProjectPicker.svelte";
  import FindingInspector from "./components/review/FindingInspector.svelte";
  import MapBar from "./components/review/MapBar.svelte";
  import MapLegend from "./components/review/MapLegend.svelte";
  import ReviewList from "./components/review/ReviewList.svelte";
  import RunBar from "./components/review/RunBar.svelte";
  import SetupPanel from "./components/settings/SetupPanel.svelte";
  import Steps, { type Step } from "./components/Steps.svelte";
  import TopBar from "./components/TopBar.svelte";
  import { groupStatus } from "./review/logic";
  import { review } from "./review/store.svelte";
  import { settings } from "./settings/store.svelte";
  import "./settings/setup.css";

  const STRINGS = {
    loading: "Loading…",
    reloading: "Reloading…",
    loadError: "Could not load the board",
    noProject: "No project open",
    stats: (b: api.Board) => `${b.layers.length} layers · ${b.pads.length} pads · ${b.vias.length} vias`,
    classicStep: (step: Step) => `${step} is not in this interface yet: it is still in the classic interface.`,
    classic: "Open the classic interface",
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

  // what the checks lack follows the saved settings
  $effect(() => {
    if (settings.config) untrack(() => void review.refreshPlan().then(() => review.refreshState()));
  });

  // asked at each visit of the step
  $effect(() => {
    if (step === "Review" && board) untrack(() => void review.checkKicad());
  });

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
    } else if (key === "escape") review.select(null);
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
    step = "Setup";
    settings.reset();
    review.reset();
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
      <main class={{ "setup-step": step === "Setup", tree: step === "Setup" && settings.tab === 0, "review-step": step === "Review" }}>
        {#if step === "Review"}
          <ReviewList {drawing} onsetup={toSetup} />
          <MapBar {drawing} {board} />
        {/if}
        <div class="board">
          <BoardView {board} {keepView} bind:instance={drawing} />
          <LayerPanel {drawing} />
        </div>
        {#if step === "Setup"}
          <SetupPanel {board} />
        {:else if step === "Review"}
          <MapLegend />
        {:else}
          <section class="step" aria-labelledby="step-title">
            <h1 id="step-title">{step}</h1>
            <p>{STRINGS.classicStep(step)} <a href="/">{STRINGS.classic}</a></p>
          </section>
        {/if}
      </main>
      {#if step === "Review" && review.finding}
        <FindingInspector />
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
  .board { flex: 1; position: relative; min-height: 0; }
  .step { flex: none; border-top: 1px solid var(--line); background: var(--panel-2); padding: 10px 16px;
    display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; }
  .step h1 { font-size: 14px; font-weight: 600; }
  .step p { color: var(--muted); }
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
  main.review-step > .board { grid-column: 2; grid-row: 2; }
  main.review-step > :global(#colorbar) { grid-column: 2; grid-row: 3; }
  /* narrow windows: the steps become a row and the inspector drops below the board */
  @media (max-width: 899px) {
    .body { overflow: auto; }
    .work { height: auto; min-height: 100%; grid-template-columns: minmax(0, 1fr); grid-template-rows: auto auto auto; align-content: start; }
    .work > :global(nav) { flex-direction: row; flex-wrap: wrap; border-right: 0; border-bottom: 1px solid var(--line); }
    .work > :global(aside) { border-left: 0; border-top: 1px solid var(--line); }
    .board { flex: none; height: 60vh; min-height: 320px; }
    main.setup-step, main.setup-step.tree { grid-template-rows: 60vh auto; }
    main > :global(.setup #tab-body) { overflow: visible; }
    main.review-step { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto 60vh auto auto; }
    main.review-step > :global(.review-list) { grid-column: 1; grid-row: 4; overflow: visible; border-right: 0;
      border-top: 1px solid var(--line); }
    main.review-step > :global(.mapbar), main.review-step > .board, main.review-step > :global(#colorbar) { grid-column: 1; }
    main.review-step > .board { grid-row: 2; height: auto; }
    main.review-step > :global(#colorbar) { grid-row: 3; }
  }
</style>
