<script lang="ts">
  // Which nets and parts each check judges ([filters] of cuprum.toml), and how much of the board each filtered one covers.
  import { onMount } from "svelte";
  import { coverageText } from "../../review/logic";
  import { review } from "../../review/store.svelte";
  import { P } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import Errors from "./Errors.svelte";

  const STRINGS = {
    note: "A check judges what matches an include pattern (or everything, with none) and no exclude pattern. " +
      "One pattern per line. The solvers still see all the copper.",
    patterns: {
      nets: "net:NAME, kind:KIND or class:NETCLASS",
      parts: "ref:REF, value:VALUE, field:NAME or field:NAME=VALUE",
      pins: "net:, kind:, class: (of the net), ref:, value: or field:NAME (of the part)",
    },
    sides: { include: "Include", exclude: "Exclude" },
    none: "No check is filtered: every check judges the whole board.",
    check: "Check to filter",
    pick: "Choose a check…",
    add: "Add filter",
    remove: "Remove",
    proposed: "Proposed by an agent",
    confirm: "Confirm",
    saved: "as saved",
    unmatched: (patterns: string[]) => `Matches nothing: ${patterns.join(", ")}`,
    unknown: "This check cannot be filtered: remove the filter.",
  };
  const SIDES = Object.entries(STRINGS.sides) as ["include" | "exclude", string][];

  let chosen = $state("");

  const plan = $derived(new Map(review.plan.map((c) => [c.id, c])));
  const filtered = $derived(Object.keys(settings.draft.filters));
  const free = $derived(review.plan.filter((c) => c.objects && !settings.draft.filters[c.id]));
  const lines = (id: string, side: string) => ((settings.draft.filters[id]?.[side] as string[] | undefined) ?? []).join("\n");

  function write(id: string, side: string, text: string) {
    const table = settings.draft.filters[id];
    if (text === "") delete table[side];
    else table[side] = text.split("\n");
    delete table.proposed; // edited by the person
  }

  function add() {
    if (!chosen) return;
    settings.draft.filters[chosen] = {};
    chosen = "";
  }

  onMount(() => {
    const confirm = () => {
      for (const table of Object.values(settings.draft.filters)) delete table.proposed;
    };
    settings.confirmers.add(confirm);
    return () => settings.confirmers.delete(confirm);
  });
</script>

<p class="muted small">{STRINGS.note}</p>
{#each filtered as id (id)}
  {const check = $derived(plan.get(id))}
  <div class="panel-box" data-filter={id}>
    <div class="row">
      <strong>{check?.title ?? id} <span class="muted small mono">{id}</span></strong>
      <button type="button" aria-label="{STRINGS.remove} {id}" onclick={() => delete settings.draft.filters[id]}>
        {STRINGS.remove}
      </button>
    </div>
    {#if check?.objects}
      {#if check.coverage}
        <span class="small" data-coverage={id}>{coverageText(check.coverage, check.objects)} <span class="muted">({STRINGS.saved})</span></span>
        {#if check.coverage.unmatched.length}<span class="field-err">{STRINGS.unmatched(check.coverage.unmatched)}</span>{/if}
      {/if}
      <span class="muted small">{STRINGS.patterns[check.objects]}</span>
    {:else if check}
      <span class="field-err">{STRINGS.unknown}</span>
    {/if}
    {#each SIDES as [side, label] (side)}
      <label class="side">
        <span class="muted small">{label}</span>
        <textarea rows="2" spellcheck="false" aria-label="{label} {id}" data-path={P.filter(id, side)}
          value={lines(id, side)} oninput={(e) => write(id, side, e.currentTarget.value)}></textarea>
      </label>
      <Errors path={P.filter(id, side)} />
    {/each}
    <Errors path={P.filterTable(id)} />
    {#if settings.draft.filters[id].proposed}
      <div class="row">
        <span class="muted small">{STRINGS.proposed}</span>
        <button type="button" onclick={() => delete settings.draft.filters[id].proposed}>{STRINGS.confirm}</button>
      </div>
    {/if}
  </div>
{:else}
  <p class="muted small">{STRINGS.none}</p>
{/each}
<div class="row">
  <select id="filter-check" aria-label={STRINGS.check} bind:value={chosen}>
    <option value="">{STRINGS.pick}</option>
    {#each free as c (c.id)}<option value={c.id}>{c.group}: {c.title}</option>{/each}
  </select>
  <button type="button" id="filter-add" disabled={!chosen} onclick={add}>{STRINGS.add}</button>
</div>

<style>
  .side { display: flex; flex-direction: column; gap: 4px; }
  textarea {
    width: 100%; resize: vertical; padding: 4px 8px; background: var(--bg); color: var(--text);
    border: 1px solid var(--line); border-radius: 6px; font: 12px var(--mono);
  }
</style>
