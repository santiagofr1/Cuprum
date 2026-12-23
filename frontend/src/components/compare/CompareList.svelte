<script lang="ts">
  // Under the board: the findings of the comparison, or what to do when there is nothing to compare.
  import { compare } from "../../compare/store.svelte";

  const STRINGS = {
    title: "Findings",
    loading: "Loading…",
    noRuns: "Compare needs two runs and there is none yet. Press Run, change something on the board or in Setup, and run again.",
    oneRun: "Compare needs two runs and there is one. Change something on the board or in Setup and press Run again.",
    none: "No errors or warnings in either run.",
    hidden: "No finding in this filter.",
    severity: { error: "error", warning: "warning", info: "note" },
  };

  let list = $state.raw<HTMLOListElement>();

  $effect(() => {
    if (!compare.selected) return;
    list?.querySelector(`[data-id="${compare.selected}"]`)?.scrollIntoView({ block: "nearest" });
  });
</script>

<section class="compare-list" aria-label={STRINGS.title}>
  {#if compare.error}
    <p id="compare-error" role="alert">{compare.error}</p>
  {:else if !compare.loaded}
    <p class="muted">{STRINGS.loading}</p>
  {:else if !compare.result}
    <p id="compare-empty">{compare.runs.length ? STRINGS.oneRun : STRINGS.noRuns}</p>
  {:else}
    <ol id="compared" bind:this={list}>
      {#each compare.visible as { n, finding: f } (f.id)}
        <li>
          <button type="button" class="finding state-{f.state}" data-id={f.id} data-state={f.state} title="id {f.id}"
            aria-current={compare.selected === f.id ? "true" : undefined} onclick={() => compare.select(f.id)}>
            <span class="num mono">{n}</span>
            <span class="text">
              <span class="tag">
                {#if f.state === "fixed"}<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8l3 3 7-8" /></svg>{/if}
                {f.state}
              </span>
              <span class="sev">{STRINGS.severity[f.severity]}</span>
              <span class="msg">{f.message}</span>
              <span class="muted small">{f.group}</span>
            </span>
          </button>
        </li>
      {/each}
    </ol>
    {#if !compare.visible.length}
      <p class="muted">{compare.numbered.length ? STRINGS.hidden : STRINGS.none}</p>
    {/if}
  {/if}
</section>

<style>
  .compare-list { overflow: auto; min-width: 0; min-height: 0; padding: 8px 12px; background: var(--panel);
    border-top: 1px solid var(--line); }
  ol { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
  .finding { width: 100%; justify-content: flex-start; align-items: flex-start; text-align: left; gap: 8px; }
  .finding[aria-current] { border-color: var(--accent); background: #24201a; }
  .text { min-width: 0; overflow-wrap: anywhere; }
  .state-new { --state: var(--cmp-new); }
  .state-fixed { --state: var(--cmp-fixed); }
  .state-still { --state: var(--cmp-still); }
  .num { flex: none; min-width: 24px; border: 1.5px solid var(--state); color: var(--state); border-radius: 4px; text-align: center;
    font-size: 11px; }
  .tag { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; text-transform: uppercase; color: var(--state);
    margin-right: 6px; }
  .tag svg { width: 12px; height: 12px; fill: none; stroke: currentColor; stroke-width: 2.5; }
  .sev { font-size: 11px; text-transform: uppercase; color: var(--muted); margin-right: 6px; }
  .msg { display: block; }
  .small { display: block; font-size: 12px; }
</style>
