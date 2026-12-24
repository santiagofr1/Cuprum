<script lang="ts">
  // Which checks run: groups and checks with what each one lacks, saved as they are ticked.
  import { coverageText, estimate, estimateText, groupsOf, seconds, selectedIds, setupTab, type PlannedCheck } from "../../review/logic";
  import { review } from "../../review/store.svelte";

  const STRINGS = {
    open: (n: number, m: number) => (m ? `Checks ${n} of ${m}` : "Checks"),
    title: "Checks to run",
    all: "All",
    none: "None",
    always: "Always runs",
    notQuick: "not part of the quick run",
    fallback: "runs with less without it",
    skipped: "skipped without it",
    estimate: (t: string) => `~${t} s`,
    missing: "Data still missing",
    allSet: "All the data the checks need is declared.",
    goTo: "Go to Setup",
    close: "Close",
    unmatched: "; a pattern of its filter matches nothing",
    notTrusted: "Not run: its rule is not trusted",
    rules: "Read the rule files",
  };

  let { onsetup, onrules }: { onsetup: (tab: number) => void; onrules: () => void } = $props();

  let open = $state(false);
  let root = $state.raw<HTMLDivElement>();
  let button = $state.raw<HTMLButtonElement>();
  let top = $state(0);

  const on = $derived(selectedIds(review.plan, review.pending));
  const selectable = $derived(review.plan.filter((c) => c.selectable && !c.blocked));
  const picked = $derived(estimate(review.plan, on));
  const missing = $derived([...new Map(review.plan.flatMap((c) => c.missing).map((m) => [m.need, m])).values()]);
  const ids = (list: PlannedCheck[]) => list.filter((c) => c.selectable && !c.blocked).map((c) => c.id);
  const ticked = (list: string[]) => list.filter((id) => on.has(id)).length;
  const checked = (e: Event) => (e.currentTarget as HTMLInputElement).checked;

  function toggle() {
    open = !open;
    top = button!.getBoundingClientRect().bottom + 4;
  }

  function go(tab: number) {
    open = false;
    onsetup(tab);
  }
</script>

<svelte:window
  onpointerdown={(e) => { if (open && !root!.contains(e.target as Node)) open = false; }}
  onkeydown={(e) => {
    if (!open || e.key !== "Escape") return;
    open = false;
    button?.focus();
  }} />

<div bind:this={root}>
  <button type="button" id="checks-btn" aria-expanded={open} aria-controls="check-picker" bind:this={button} onclick={toggle}>
    {STRINGS.open(picked.picked, selectable.length)}
  </button>
  {#if open}
    <div id="check-picker" role="dialog" aria-label={STRINGS.title} style:top="{top}px">
      <div class="head">
        <button type="button" id="run-all-boxes" disabled={review.running} onclick={() => review.choose(ids(review.plan), true)}>{STRINGS.all}</button>
        <button type="button" id="run-no-boxes" disabled={review.running} onclick={() => review.choose(ids(review.plan), false)}>{STRINGS.none}</button>
        <span id="run-estimate" class="muted">{estimateText(picked)}</span>
        <span class="spacer"></span>
        <button type="button" onclick={() => (open = false)}>{STRINGS.close}</button>
      </div>
      <section id="missing">
        <h3>{STRINGS.missing}</h3>
        {#each missing as m (m.need)}
          <div class="need">
            <span>{m.message}</span>
            {#if setupTab(m.tab) !== null}<button type="button" onclick={() => go(setupTab(m.tab)!)}>{STRINGS.goTo}</button>{/if}
          </div>
        {:else}
          <p class="muted">{STRINGS.allSet}</p>
        {/each}
      </section>
      {#each groupsOf(review.plan) as group (group)}
        {const checks = $derived(review.plan.filter((c) => c.group === group))}
        {const these = $derived(ids(checks))}
        <h3>
          {#if these.length}
            <label>
              <input type="checkbox" data-box="group:{group}" disabled={review.running}
                checked={ticked(these) === these.length} indeterminate={ticked(these) > 0 && ticked(these) < these.length}
                onchange={(e) => review.choose(these, checked(e))} />
              {group}
            </label>
          {:else}{group}{/if}
        </h3>
        {#if group === "Rules"}<button type="button" id="picker-rules" onclick={() => { open = false; onrules(); }}>{STRINGS.rules}</button>{/if}
        {#each checks as c (c.id)}
          <div class="check" data-check={c.id}>
            <label>
              <input type="checkbox" data-box={c.id} checked={!c.selectable || (!c.blocked && on.has(c.id))}
                disabled={!c.selectable || !!c.blocked || review.running} title={c.selectable ? undefined : STRINGS.always}
                onchange={(e) => review.choose([c.id], checked(e))} />
              <span>{c.title}</span>
              {#if c.last_elapsed_s !== null}<span class="time muted mono">{STRINGS.estimate(seconds(c.last_elapsed_s))}</span>{/if}
            </label>
            {#if c.coverage && c.objects}
              <p class="muted note" data-coverage={c.id}>{coverageText(c.coverage, c.objects)}{c.coverage.unmatched.length ? STRINGS.unmatched : ""}</p>
            {/if}
            {#if c.blocked}<p class="muted note" data-blocked={c.id}>{STRINGS.notTrusted}</p>{/if}
            {#if review.mode === "quick" && c.selectable && !c.blocked && !c.quick}<p class="muted note">{STRINGS.notQuick}</p>{/if}
            {#each c.missing as m (m.need)}
              <p class="muted note">{m.message} ({c.has_fallback ? STRINGS.fallback : STRINGS.skipped})</p>
            {/each}
          </div>
        {/each}
      {/each}
    </div>
  {/if}
</div>

<style>
  #check-picker {
    position: fixed; z-index: 30; right: 8px; width: min(460px, calc(100vw - 16px)); max-height: min(75vh, 700px);
    overflow: auto; background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 12px;
    box-shadow: 0 8px 24px #0009;
  }
  .head, .need { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .need { justify-content: space-between; margin: 4px 0; color: var(--prov-missing); font-size: 12px; }
  .spacer { flex: 1; }
  h3 { font-size: 13px; margin-top: 12px; }
  label { display: flex; align-items: center; gap: 8px; min-height: var(--target); cursor: pointer; }
  .check { padding-left: 16px; }
  .time { margin-left: auto; font-size: 11px; white-space: nowrap; }
  .note { font-size: 12px; padding-left: 26px; }
</style>
