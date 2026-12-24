<script lang="ts">
  // The Run controls of the top bar, on every step: mode, run with its estimate, which checks, run on save, the report
  // and what state the results are in.
  import { boardState, estimate, runLabel, selectedIds } from "../../review/logic";
  import { reportScales } from "../../scales/logic";
  import { scales } from "../../scales/store.svelte";
  import { review, type Mode } from "../../review/store.svelte";
  import CheckPicker from "./CheckPicker.svelte";
  import RulesDialog from "./RulesDialog.svelte";

  const STRINGS = {
    modeName: "Run mode",
    quick: "Quick",
    full: "Full",
    cancel: "Cancel",
    cancelling: "Cancelling…",
    running: (n: number, m: number) => (m ? `Running ${n} of ${m}` : "Starting…"),
    some: "Some checks never ran: the estimate leaves them out",
    watch: "Run on save",
    watchHint: "Run again when the board or a schematic sheet is saved",
    watchMode: "Run on save mode",
    report: "Report",
    download: "Download report",
    latest: (t: string) => `Latest result: ${t}`,
    whatIf: "What-if",
    rules: "Rules",
    untrusted: "Rules not trusted",
  };

  let { onsetup }: { onsetup: (tab: number) => void } = $props();

  const on = $derived(selectedIds(review.plan, review.pending));
  const run = $derived(estimate(review.plan, on, review.mode));
  const nothing = $derived(run.total > 0 && !run.picked);
  const done = $derived(review.live.filter((r) => r.status !== "queued" && r.status !== "running").length);
  // the report draws the maps with the scales chosen here
  const chosen = $derived(reportScales(review.allMaps, scales.choices));
  const reportUrl = (download = false) => {
    const q = new URLSearchParams({
      ...(download ? { download: "1" } : {}), ...(chosen ? { scales: chosen } : {}),
      ...(review.run?.what_if ? { run: review.run.id } : {}), // without it the report is of the board's latest run
    }).toString();
    return q ? `/api/report?${q}` : "/api/report";
  };
  const checked = (e: Event) => (e.currentTarget as HTMLInputElement).checked;

  let rulesDialog: RulesDialog;
  const hasRules = $derived(review.plan.some((c) => c.group === "Rules"));
  const untrusted = $derived(review.plan.some((c) => c.blocked));
</script>

<div class="run">
  <div class="seg" role="group" aria-label={STRINGS.modeName}>
    {#each ["quick", "full"] as const as mode (mode)}
      <button type="button" data-mode={mode} aria-pressed={review.mode === mode} disabled={review.running}
        onclick={() => (review.mode = mode)}>{STRINGS[mode]}</button>
    {/each}
  </div>
  <button type="button" id="run-btn" class="primary" disabled={review.running || nothing}
    title={run.partial && run.seconds !== null ? STRINGS.some : undefined} onclick={() => review.start()}>
    {runLabel(review.mode, run)}
  </button>
  {#if review.running}
    <span id="run-progress" class="mono" role="status">{STRINGS.running(done, review.live.length)}</span>
    <button type="button" id="cancel-btn" disabled={review.cancelling || !review.runId} onclick={() => review.cancel()}>
      {review.cancelling ? STRINGS.cancelling : STRINGS.cancel}
    </button>
  {/if}
  <span id="run-msg" class="muted" role="status">{review.message}</span>
  <CheckPicker {onsetup} onrules={() => void rulesDialog.show()} />
  {#if hasRules}
    <button type="button" id="rules-btn" class={{ untrusted }} onclick={() => void rulesDialog.show()}>
      {untrusted ? STRINGS.untrusted : STRINGS.rules}
    </button>
  {/if}
  <RulesDialog bind:this={rulesDialog} />
  <label class="watch" title={STRINGS.watchHint}>
    <input type="checkbox" id="watch-box" checked={review.watch.enabled}
      onchange={(e) => review.setWatch(checked(e), review.watch.mode)} />
    {STRINGS.watch}
  </label>
  <select id="watch-mode" aria-label={STRINGS.watchMode} value={review.watch.mode}
    onchange={(e) => {
      const mode = e.currentTarget.value as Mode;
      if (review.watch.enabled) void review.setWatch(true, mode);
      else review.watch = { enabled: false, mode };
    }}>
    <option value="quick">{STRINGS.quick}</option>
    <option value="full">{STRINGS.full}</option>
  </select>
  {#if review.run && !review.running}
    <a class="button" id="report-open" href={reportUrl()} target="_blank" rel="noreferrer">{STRINGS.report}</a>
    <a class="button" id="report-save" href={reportUrl(true)} download>{STRINGS.download}</a>
  {/if}
  <span id="board-state" class="muted" title={review.run ? STRINGS.latest(review.run.started.replace("T", " ")) : undefined}>{review.run?.what_if ? `${STRINGS.whatIf} · ` : ""}{boardState(review.run, review.modified)}</span>
</div>

<style>
  .run { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; flex-basis: 100%; min-width: 0; }
  .seg { display: flex; }
  .seg button { border-radius: 0; color: var(--muted); }
  .seg button:first-child { border-radius: 6px 0 0 6px; }
  .seg button:last-child { border-radius: 0 6px 6px 0; border-left: 0; }
  .seg button[aria-pressed="true"] { color: var(--accent); background: #24201a; }
  .watch { display: flex; align-items: center; gap: 8px; min-height: var(--target); cursor: pointer; }
  select { min-height: var(--target); padding: 4px 8px; background: var(--bg); color: var(--text);
    border: 1px solid var(--line); border-radius: 6px; font: inherit; }
  #run-msg, #board-state, #run-progress { font-size: 12px; min-width: 0; overflow-wrap: anywhere; }
  #run-msg:empty { display: none; }
  #rules-btn.untrusted { color: var(--warn); border-color: var(--warn); }
</style>
