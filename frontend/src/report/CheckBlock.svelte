<script lang="ts">
  // One check of the report: closed until opened; its map, simulator output, fixed findings and findings.
  import type { Board } from "../api/client";
  import FindingItem from "../components/review/FindingItem.svelte";
  import MapLegend from "../components/review/MapLegend.svelte";
  import StatusRing from "../components/review/StatusRing.svelte";
  import { acceptedReason, mapLabel, type Numbered, type Overlay, type Row } from "../review/logic";
  import { views } from "../scales/logic";
  import { spot, THUMB_MM, type Thumbs } from "./thumbs";

  const STRINGS = {
    findings: (n: number) => `${n} finding${n === 1 ? "" : "s"}`,
    status: { fail: "fail", warn: "warn", pass: "pass", info: "info", skipped: "skipped", notrun: "not run" } as Record<string, string>,
    map: "Map",
    noMap: "No map",
    showAll: (n: number) => `Show all ${n}`,
    noFindings: "No findings.",
    fixed: (n: number) => `Fixed since last run (${n})`,
    around: (x: number, y: number) => `Board around x ${x}, y ${y} mm`,
  };
  const SHOWN = 20;

  let { row, numbered, board, pictures, thumbs, chosen, filtered, onopen, onclose, onmap, onfinding, offBoard }: {
    row: Row;
    numbered: Numbered[];
    board: Board;
    pictures: Record<string, string>;
    thumbs: Thumbs;
    /** The map of this check on the board, "" none. */
    chosen: string;
    filtered: boolean;
    onopen: () => void;
    onclose: () => void;
    onmap: (id: string) => void;
    onfinding: (f: Numbered["finding"]) => void;
    offBoard: (f: Numbered["finding"]) => boolean;
  } = $props();

  interface Sim { name: string; status: string; exit: number; output: string }
  interface Fixed { group: string; title: string; message: string; severity: string }

  const sims = $derived((row.data?.sims ?? []) as Sim[]);
  const fixed = $derived((row.data?.fixed ?? []) as Fixed[]);
  const overlay = $derived(row.overlays.find((o) => o.id === chosen));
  const bar = $derived(overlay ? views([overlay], {}).bars[0] : null);
  const label = (o: Overlay) => mapLabel({ ...o, check: o.title || row.title });
  let all = $state(false);
</script>

<details class={["check-block", { filtered }]} id="check-{row.id}" data-status={row.status}
  ontoggle={(e) => { if (!e.currentTarget.open) onclose(); }}>
  <!-- the click comes from the mouse and from the keyboard, before the block toggles -->
  <summary onclick={(e) => { if (!(e.currentTarget.parentElement as HTMLDetailsElement).open) onopen(); }}>
    <StatusRing status={row.status} />
    <div class="chead">
      <div class="title">
        <span>{row.title}</span><span class="badge {row.status}">{STRINGS.status[row.status!]}</span>
        <span class="nfind muted">{STRINGS.findings(row.findings.length)}</span>
      </div>
      <div class="summary muted">{row.summary}</div>
    </div>
  </summary>
  <div class="cbody">
    {#if row.overlays.length}
      <div class="map-box">
        <select class="map-select" aria-label={STRINGS.map} value={chosen} onchange={(e) => onmap(e.currentTarget.value)}>
          <option value="">{STRINGS.noMap}</option>
          {#each row.overlays as o (o.id)}<option value={o.id}>{label(o)}</option>{/each}
        </select>
        <MapLegend readonly id="colorbar-{row.id}" bars={bar ? [{ title: "", bar }] : []} />
        {#each row.overlays as o (o.id)}
          <figure class="static">
            <img class="static" src={pictures[o.id]} alt={o.title} />
            <figcaption>{label(o)}</figcaption>
          </figure>
        {/each}
      </div>
    {/if}
    {#each sims as s (s.name)}
      <details class="extra"><summary>{s.name}: {s.status} (exit {s.exit})</summary><pre>{s.output}</pre></details>
    {/each}
    {#if fixed.length}
      <details class="extra">
        <summary>{STRINGS.fixed(fixed.length)}</summary>
        {#each fixed as f, i (i)}<p>{f.group} · {f.title}: {f.message}</p>{/each}
      </details>
    {/if}
    {#if numbered.length}
      <ol class="findings">
        {#each numbered as x, i (x.finding.id ?? i)}
          {const f = $derived(x.finding)}
          {const at = $derived(spot(board, f))}
          <li class={{ more: i >= SHOWN && !all }}>
            <FindingItem n={x.n} finding={f} check={row.title} accepted={acceptedReason(f) !== null} offBoard={offBoard(f)}
              onclick={() => onfinding(f)}>
              {#snippet tags()}
                <span class="tags">
                  {#each f.provenance as p, k (k)}
                    <span class="tag src-{String(p.source).split(' ')[0]}">{p.what} · {p.source}</span>
                  {/each}
                </span>
              {/snippet}
            </FindingItem>
            {#if at}
              <!-- the same as the button beside it, for the mouse -->
              <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
              <figure class="thumb" onclick={() => onfinding(f)}>
                <svg role="img" aria-label={STRINGS.around(at.x, at.y)}
                  viewBox="{at.x - THUMB_MM[0] / 2} {at.y - THUMB_MM[1] / 2} {THUMB_MM[0]} {THUMB_MM[1]}"
                  {@attach (svg: SVGSVGElement) => thumbs.watch(svg, at)}></svg>
                <figcaption>x {at.x.toFixed(2)}, y {at.y.toFixed(2)} mm{at.layer ? ` · ${at.layer}` : ""}</figcaption>
              </figure>
            {/if}
          </li>
        {/each}
      </ol>
      {#if numbered.length > SHOWN && !all}
        <button type="button" class="show-all" onclick={() => (all = true)}>{STRINGS.showAll(numbered.length)}</button>
      {/if}
    {:else if !row.overlays.length && !sims.length && !fixed.length}
      <p class="muted">{STRINGS.noFindings}</p>
    {/if}
  </div>
</details>
