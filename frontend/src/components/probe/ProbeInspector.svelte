<script lang="ts">
  // The pins and what the run has at each: one table per quantity, with the difference from pin 1.
  import { missingKinds, quantities, reading } from "../../probe/logic";
  import { probe } from "../../probe/store.svelte";
  import { review } from "../../review/store.svelte";

  const STRINGS = {
    title: "Probes",
    hint: "Click the board to place a probe. Escape leaves the tool.",
    noNet: "no copper",
    reading: "reading…",
    remove: (n: number) => `Remove probe ${n}`,
    removeAll: "Remove all",
    pin: "Pin",
    value: "Value",
    delta: "From 1",
    outside: "no copper",
    notStored: "not stored",
    missing: (kinds: string) => `Not in this run: ${kinds}.`,
    old: "Some maps of this run kept no values: run the checks again to probe them.",
  };

  const tables = $derived(quantities(probe.pins, review.chosenMap?.case));
  const missing = $derived(probe.pins.some((p) => p.values.length) ? missingKinds(probe.pins) : []);
  const old = $derived(probe.pins.some((p) => p.values.some((v) => !v.stored)));
  const signed = (v: number, unit: string) => `${v > 0 ? "+" : ""}${reading(v, unit)}`;
</script>

<aside aria-label={STRINGS.title} id="probe-inspector">
  <h2>{STRINGS.title}</h2>
  {#if probe.active || !probe.pins.length}<p class="muted">{STRINGS.hint}</p>{/if}
  {#if probe.pins.length}
    <ul class="pins">
      {#each probe.pins as p (p.n)}
        <li data-probe={p.n}>
          <span class="n">{p.n}</span>
          <span class="where">
            <span class="mono net">{p.reading ? STRINGS.reading : (p.net ?? STRINGS.noNet)}</span>
            <span class="muted mono">{p.layer} · {p.x.toFixed(2)}, {p.y.toFixed(2)}</span>
            {#if p.error}<span class="err">{p.error}</span>{/if}
          </span>
          <button type="button" aria-label={STRINGS.remove(p.n)} title={STRINGS.remove(p.n)} onclick={() => probe.remove(p.n)}>×</button>
        </li>
      {/each}
    </ul>
    <button type="button" id="probe-clear" onclick={() => probe.clear()}>{STRINGS.removeAll}</button>
    {#each tables as q (q.kind)}
      <section data-quantity={q.kind}>
        <h3>{q.title}{q.case ? ` · ${q.case}` : ""}</h3>
        <p class="muted small">{q.label}</p>
        <table>
          <thead><tr><th>{STRINGS.pin}</th><th>{STRINGS.value}</th><th>{STRINGS.delta}</th></tr></thead>
          <tbody>
            {#each q.rows as r (r.n)}
              <tr data-pin={r.n}>
                <td>{r.n}</td>
                <td class="mono value">{r.reading ? STRINGS.reading : r.value !== null ? reading(r.value, q.unit) : r.stored ? STRINGS.outside : STRINGS.notStored}</td>
                <td class="mono delta">{r.delta === null ? "–" : signed(r.delta, q.unit)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </section>
    {/each}
    {#if old}<p class="muted small">{STRINGS.old}</p>{/if}
    {#if missing.length}<p class="muted small" id="probe-missing">{STRINGS.missing(missing.join(", "))}</p>{/if}
  {/if}
</aside>

<style>
  aside { background: var(--panel); border-left: 1px solid var(--line); padding: 16px; overflow: auto; min-width: 0; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin-bottom: 12px; }
  h3 { font-size: 13px; margin: 16px 0 2px; overflow-wrap: anywhere; }
  p { margin: 0 0 8px; }
  .small { font-size: 12px; }
  .pins { list-style: none; margin: 0 0 8px; padding: 0; }
  li { display: flex; align-items: center; gap: 8px; padding: 4px 0; border-bottom: 1px solid var(--line); }
  .n { flex: none; width: 20px; height: 20px; border-radius: 50%; background: var(--accent); color: var(--bg); text-align: center;
    font: 600 12px/20px var(--mono); }
  .where { flex: 1; min-width: 0; display: flex; flex-direction: column; font-size: 12px; overflow-wrap: anywhere; }
  .net { font-size: 13px; }
  .err { color: var(--fail); }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { text-align: left; padding: 3px 4px; border-bottom: 1px solid var(--line); }
  th { color: var(--muted); font-weight: 400; }
</style>
