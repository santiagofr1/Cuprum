<script lang="ts">
  // The tables some groups have: temperatures and energy balance, voltage budget, power tree.
  import type { Row } from "../../review/logic";
  import { balanceBlocks, budgetLines, thermalParts, treeSections, VIAS_SHOWN, viaTable, type ViaLine } from "../../review/tables";

  const STRINGS = {
    parts: "Part temperatures",
    cols: ["Part", "Temp °C", "Max °C", "Margin K", "Kind"],
    notComputed: "not computed",
    balance: "Energy balance",
    scenario: (s: string) => `Scenario '${s}'`,
    watts: "W",
    budget: "Voltage budget",
    budgetCols: ["Load", "Voltage V", "Drop mV", "Margin mV"],
    tree: "Power tree",
    vias: "Vias and plated holes",
    viaCols: ["Hole", "Current A", "Allowed A", "Ratio"],
    viasOld: "This run kept no via table: run the checks again.",
    viasCut: (n: number, all: number) => `The ${n} with the most current of ${all}; the CSV export has all of them.`,
  };

  let { group, rows, onpart, onvia }: {
    group: string;
    rows: Row[];
    onpart: (ref: string) => void;
    onvia: (at: { x: number; y: number; net: string; layer: string }, mark: "fail" | "warn" | "info") => void;
  } = $props();

  const parts = $derived(group === "Thermal" ? thermalParts(rows) : []);
  const balance = $derived(group === "Thermal" ? balanceBlocks(rows) : []);
  const budget = $derived(group === "Voltage" ? budgetLines(rows) : []);
  const tree = $derived(group === "Current" ? treeSections(rows) : []);
  const vias = $derived(group === "Current" ? viaTable(rows) : { lines: [], old: false });
  let picked = $state("");
  let pickedVia = $state<ViaLine | null>(null);
  const MARK = { pass: "info", warn: "warn", fail: "fail" } as const;

  function locate(v: ViaLine) {
    pickedVia = v;
    onvia({ x: v.x, y: v.y, net: v.net, layer: v.layers[0] }, MARK[v.status]);
  }
</script>

{#if parts.length}
  <div id="thermal-parts">
    <h3>{STRINGS.parts}</h3>
    <table>
      <thead><tr>{#each STRINGS.cols as c (c)}<th>{c}</th>{/each}</tr></thead>
      <tbody>
        {#each parts as p (p.ref)}
          <tr data-ref={p.ref} data-status={p.status} title={p.note || undefined} class={{ sel: picked === p.ref }}>
            <td><button type="button" onclick={() => { picked = p.ref; onpart(p.ref); }}>
              <span class="dot {p.status}" aria-label={p.status}></span>{p.ref}</button></td>
            {#if p.temp === null}<td class="muted">{STRINGS.notComputed}</td>{:else}<td class="n">{p.temp.toFixed(1)}</td>{/if}
            <td class="n">{p.limit.toFixed(1)}</td>
            <td class="n">{p.margin === null ? "-" : p.margin.toFixed(1)}</td>
            <td class="muted">{p.kind}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
{/if}
{#if balance.length}
  <div id="energy-balance">
    <h3>{STRINGS.balance}</h3>
    {#each balance as b (b.scenario)}
      {#if balance.length > 1}<h4>{STRINGS.scenario(b.scenario)}</h4>{/if}
      <table data-scenario={b.scenario}>
        <thead><tr><th></th><th class="n">{STRINGS.watts}</th></tr></thead>
        <tbody>
          {#each b.lines as line, i (i)}
            {#if line.kind === "section"}<tr><th colspan="2">{line.label}</th></tr>
            {:else}<tr class={line.kind}><td>{line.label}</td><td class="n">{line.value}</td></tr>{/if}
          {/each}
        </tbody>
      </table>
    {/each}
  </div>
{/if}
{#if budget.length}
  <div id="voltage-budget">
    <h3>{STRINGS.budget}</h3>
    <table>
      <thead><tr>{#each STRINGS.budgetCols as c (c)}<th>{c}</th>{/each}</tr></thead>
      <tbody>
        {#each budget as r, i (i)}
          <tr class="main" data-load={r.load} data-status={r.status}>
            <td><span class="dot {r.dot}" aria-label={r.status}></span>{r.name}</td>
            <td class="n">{r.voltage}</td><td class="n">{r.drop}</td><td class="n">{r.margin}</td>
          </tr>
          <tr class="note"><td colspan="4" class="muted">{r.note}</td></tr>
        {/each}
      </tbody>
    </table>
  </div>
{/if}
{#if vias.old}<p class="muted" id="vias-old">{STRINGS.viasOld}</p>{/if}
{#if vias.lines.length}
  <div id="via-table">
    <h3>{STRINGS.vias}</h3>
    <table>
      <thead><tr>{#each STRINGS.viaCols as c (c)}<th>{c}</th>{/each}</tr></thead>
      <tbody>
        {#each vias.lines.slice(0, VIAS_SHOWN) as v, i (i)}
          <tr data-status={v.status} title="{v.net} · {v.case} · {v.drill_mm} mm drill" class={{ sel: pickedVia === v }}>
            <td><button type="button" onclick={() => locate(v)}>
              <span class="dot {v.status}" aria-label={v.status}></span>{v.name} ({v.x.toFixed(1)}, {v.y.toFixed(1)})</button></td>
            <td class="n">{v.amps.toFixed(3)}</td>
            <td class="n">{v.allowed_amps.toFixed(3)}</td>
            <td class="n">{v.ratio.toFixed(2)}</td>
          </tr>
        {/each}
      </tbody>
    </table>
    {#if vias.lines.length > VIAS_SHOWN}<p class="muted">{STRINGS.viasCut(VIAS_SHOWN, vias.lines.length)}</p>{/if}
  </div>
{/if}
{#if tree.length}
  <div id="power-tree">
    <h3>{STRINGS.tree}</h3>
    {#each tree as section (section.title)}
      {#if section.title}<h4>{section.title}</h4>{/if}
      <ul>
        {#each section.lines as n (n.id)}
          <li class="tree-{n.kind}" style:margin-left="{n.depth * 12}px" title={n.why || undefined}>
            <strong>{n.label}</strong> <span class="muted">{n.where}</span> <span class="src">{n.source}</span>
            {#each n.values as v, i (i)}<div>{v}</div>{/each}
          </li>
        {/each}
      </ul>
    {/each}
  </div>
{/if}

<style>
  h3 { font-size: 13px; margin: 16px 0 4px; }
  h4 { font-size: 12px; margin: 8px 0 4px; color: var(--muted); }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th { text-align: left; color: var(--muted); font-weight: 400; padding: 3px 4px; }
  td { padding: 3px 4px; border-top: 1px solid var(--line); vertical-align: top; overflow-wrap: anywhere; }
  .n { text-align: right; font-family: var(--mono); }
  #via-table td { vertical-align: middle; }
  tr.total td { font-weight: 600; }
  tr.bad td { color: var(--fail); }
  tr.sel td { background: #24201a; }
  td button { justify-content: flex-start; background: none; border: 0; padding: 0; min-width: 0; gap: 4px; }
  .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 4px; background: var(--prov-default); }
  .dot.pass { background: var(--pass); }
  .dot.warn { background: var(--warn); }
  .dot.fail { background: var(--fail); }
  ul { list-style: none; margin: 0; padding: 0; font-size: 12px; }
  li { padding: 4px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
  .src { border: 1px solid var(--line); border-radius: 8px; padding: 0 6px; font-size: 11px; }
</style>
