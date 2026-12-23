<script lang="ts">
  // What changed between the two runs: in words, in counts and in the values they store.
  import { change, changeText, figure, KINDS, STATE_TEXT, type ComparedValue } from "../../compare/logic";
  import { compare } from "../../compare/store.svelte";

  const STRINGS = {
    title: "Inspector",
    changed: "What changed",
    same: "Before and Now are the same run: choose another one above.",
    counts: { new: "new", fixed: "fixed", still: "still" },
    values: "Key values",
    noValues: "Neither run stores a value that can be compared.",
    value: "Value", before: "Before", now: "Now", change: "Change",
  };

  const result = $derived(compare.result!);
  const groups = $derived(Object.entries(KINDS)
    .map(([kind, name]) => [name, result.values.filter((v: ComparedValue) => v.kind === kind)] as const)
    .filter(([, values]) => values.length));
</script>

<aside aria-label={STRINGS.title} id="compare-inspector">
  {#if compare.finding}
    {const f = $derived(compare.finding.finding)}
    <section id="compare-selected">
      <p class="tag {f.state}">{STATE_TEXT[f.state]}</p>
      <p>{f.message}</p>
    </section>
  {/if}
  <h2>{STRINGS.changed}</h2>
  <p id="change-text">{changeText(result)}</p>
  {#if result.before.id === result.after.id}<p class="muted">{STRINGS.same}</p>{/if}
  <p id="compare-counts">
    {#each ["new", "fixed", "still"] as const as s (s)}
      <span class="count {s}" data-count={s}><b class="mono">{result.counts[s]}</b> {STRINGS.counts[s]}</span>
    {/each}
  </p>
  <h2>{STRINGS.values}</h2>
  {#each groups as [name, values] (name)}
    <table>
      <caption>{name} <span class="muted">({values[0].unit})</span></caption>
      <thead><tr><th>{STRINGS.value}</th><th>{STRINGS.before}</th><th>{STRINGS.now}</th><th>{STRINGS.change}</th></tr></thead>
      <tbody>
        {#each values as v (v.name)}
          {const c = $derived(change(v))}
          <tr data-kind={v.kind}>
            <td class="mono">{v.name}</td><td class="mono">{figure(v.before)}</td><td class="mono">{figure(v.after)}</td>
            <td class={c.kind}>{c.text}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  {:else}
    <p class="muted">{STRINGS.noValues}</p>
  {/each}
</aside>

<style>
  aside { background: var(--panel); border-left: 1px solid var(--line); padding: 16px; overflow: auto; min-width: 0; }
  aside > * + * { margin-top: 10px; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
  #compare-selected { border-bottom: 1px solid var(--line); padding-bottom: 10px; overflow-wrap: anywhere; }
  #compare-counts { display: flex; flex-wrap: wrap; gap: 6px; }
  .count { border: 1px solid; border-radius: 12px; padding: 1px 10px; }
  .new { color: var(--cmp-new); }
  .fixed { color: var(--cmp-fixed); }
  .still { color: var(--cmp-still); }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  caption { text-align: left; font-weight: 600; font-size: 13px; }
  th, td { text-align: left; padding: 3px 6px 3px 0; border-bottom: 1px solid var(--line); vertical-align: top; overflow-wrap: anywhere; }
  th { color: var(--muted); font-weight: 400; }
  td.better { color: var(--cmp-fixed); }
  td.worse { color: var(--cmp-new); }
  td.same, td.unknown { color: var(--muted); }
</style>
