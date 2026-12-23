<script lang="ts">
  // The left column of the Review step: the check groups, and of the selected one its checks, findings and tables.
  import {
    checkNote, groupLabel, groupStatus, groupSummary, setupTab, STATUSES, type Row, type Severity,
  } from "../../review/logic";
  import { review } from "../../review/store.svelte";
  import { tableUrl } from "../../api/client";
  import type { BoardDrawing } from "../../board/drawing";
  import GroupTables from "./GroupTables.svelte";
  import StatusRing from "./StatusRing.svelte";

  const STRINGS = {
    title: "Review",
    groups: "Check groups",
    counts: { pass: "pass", warn: "warn", fail: "fail", info: "info", skipped: "skipped", notrun: "not run" } as const,
    export: "Export CSV",
    tables: [["findings", "Findings"], ["vias", "Vias"], ["drops", "Drops"], ["temperatures", "Temperatures"]] as const,
    mark: "Mark in KiCad",
    markHint: "Put the errors and warnings in KiCad's DRC markers",
    unmark: "Clear marks",
    goTo: "Go to Setup",
    fixed: (n: number) => `Fixed since last run (${n})`,
    findings: "Findings",
    filters: "Filters",
    severities: { error: "Errors", warning: "Warnings", info: "Notes" } as const,
    severity: { error: "error", warning: "warning", info: "note" } as const,
    newOnly: "New only",
    accepted: "Show accepted",
    newTag: "new",
    acceptedTag: "accepted",
    schematicOnly: "schematic only",
    none: "No results yet. Press Run.",
    stale: "These findings are from the run before; the new ones come when this one ends.",
    hidden: "The filters hide every finding of this group.",
    allPassed: "Every check of this group passed with the data it had.",
    noFindings: "No findings. Not every check of this group ran: see above.",
    unknown: "No findings.",
  };

  let { drawing, onsetup }: { drawing: BoardDrawing | null; onsetup: (tab: number) => void } = $props();

  interface Sim {
    name: string;
    status: string;
    exit: number;
    output: string;
  }
  interface Fixed {
    group: string;
    title: string;
    message: string;
    severity: string;
  }

  const sims = (r: Row) => (r.data?.sims ?? []) as Sim[];
  const fixed = (r: Row) => (r.data?.fixed ?? []) as Fixed[];
  const planned = (id: string) => review.plan.find((c) => c.id === id);
  const needs = (r: Row) => (r.status === "skipped" || r.status === "notrun" || !r.status ? (planned(r.id)?.missing ?? []) : []);
  const place = (w: { layer?: string | null; net?: string | null }) => [w.layer, w.net].filter(Boolean).join(" · ");
  const passed = $derived(review.storedRows.every((r) => r.status === "pass" || r.status === "info"));
  const checked = (e: Event) => (e.currentTarget as HTMLInputElement).checked;
  // a finding of the schematic with nothing to show on the board
  const offBoard = (w: { sheet?: unknown; x?: number | null; refs?: string[] | null; net?: string | null }) =>
    w.sheet !== undefined && typeof w.x !== "number" && !drawing?.board?.footprints.some((f) => w.refs?.includes(f.ref)) &&
    !drawing?.board?.nets.some((n) => n.name === w.net);

  let list = $state.raw<HTMLOListElement>();

  // the selection made on the board or with the keys is brought into view
  $effect(() => {
    if (!review.selected) return;
    list?.querySelector(`[data-id="${review.selected}"]`)?.scrollIntoView({ block: "nearest" });
  });
</script>

<section class="review-list" aria-label={STRINGS.title}>
  {#if review.run}
    <p id="counts">
      {#each STATUSES as s (s)}
        <span class="badge {s}">{(review.run.counts as Record<string, number>)[s] ?? 0} {STRINGS.counts[s]}</span>
      {/each}
    </p>
  {/if}
  {#if review.run && !review.running}
    <div class="row exports" id="exports">
      <span class="muted small">{STRINGS.export}</span>
      {#each STRINGS.tables as [name, label] (name)}
        <a href={tableUrl(review.run.id, name)} download data-table={name}>{label}</a>
      {/each}
    </div>
  {/if}
  {#if review.kicad && review.run && !review.running && !review.run?.what_if}
    <div class="row">
      <button type="button" id="kicad-mark" title={STRINGS.markHint} onclick={() => review.markInKicad()}>{STRINGS.mark}</button>
      <button type="button" id="kicad-unmark" onclick={() => review.clearKicad()}>{STRINGS.unmark}</button>
    </div>
  {/if}
  {#if review.kicadMessage}<p id="kicad-msg" class="muted small" role="status">{review.kicadMessage}</p>{/if}

  <nav id="groups" aria-label={STRINGS.groups}>
    {#each review.groups as group, i (group)}
      {const rows = $derived(review.rows.filter((r) => r.group === group))}
      {const status = $derived(groupStatus(rows))}
      <button type="button" data-group={group} data-status={status} aria-pressed={group === review.current}
        aria-keyshortcuts={i < 8 ? String(i + 1) : undefined} onclick={() => review.openGroup(group)}>
        <StatusRing {status} /><span class="name">{group}</span><span class="label {status}">{groupLabel(rows)}</span>
      </button>
    {/each}
  </nav>

  {#if review.current}
    <div id="group-view" data-group={review.current}>
      <p id="group-summary">{groupSummary(review.current, review.groupRows)}</p>
      {#each review.groupRows as r (r.id)}
        <div class="check" data-check={r.id} data-status={r.status ?? "notrun"}>
          <StatusRing status={r.status} />
          <div>
            <div>{r.title}</div>
            <div class="muted small">{checkNote(r)}</div>
            {#each needs(r) as m (m.need)}
              <div class="need">
                <span>{m.message}</span>
                {#if setupTab(m.tab) !== null}
                  <button type="button" onclick={() => onsetup(setupTab(m.tab)!)}>{STRINGS.goTo}</button>
                {/if}
              </div>
            {/each}
            {#each sims(r) as s (s.name)}
              <details class="sim-out"><summary>{s.name}: {s.status} (exit {s.exit})</summary><pre>{s.output}</pre></details>
            {/each}
            {#if fixed(r).length}
              <details class="fixed-list">
                <summary>{STRINGS.fixed(fixed(r).length)}</summary>
                {#each fixed(r) as f, i (i)}<p class="small">{f.group} · {f.title}: {f.message}</p>{/each}
              </details>
            {/if}
          </div>
        </div>
      {/each}
    </div>

    <h2>{STRINGS.findings}</h2>
    {#if !review.run}
      <p class="muted">{STRINGS.none}</p>
    {:else}
      {#if review.running}<p class="muted small">{STRINGS.stale}</p>{/if}
      <fieldset id="filters">
        <legend class="sr">{STRINGS.filters}</legend>
        {#each ["error", "warning", "info"] as Severity[] as s (s)}
          <label>
            <input type="checkbox" data-filter={s} checked={review.filters.severity[s]}
              onchange={(e) => (review.filters.severity[s] = checked(e))} />{STRINGS.severities[s]}
          </label>
        {/each}
        <label><input type="checkbox" data-filter="new" bind:checked={review.filters.newOnly} />{STRINGS.newOnly}</label>
        <label><input type="checkbox" data-filter="accepted" bind:checked={review.filters.accepted} />{STRINGS.accepted}</label>
      </fieldset>
      <ol id="findings" bind:this={list}>
        {#each review.visible as x (x.finding.id)}
          {const f = $derived(x.finding)}
          <li>
            <button type="button" class="finding sev-{f.severity}" data-id={f.id} title="id {f.id}"
              aria-current={review.selected === f.id ? "true" : undefined} onclick={() => review.select(f.id, true)}>
              <span class="num mono">{x.n}</span>
              <span>
                <span class="sev">{STRINGS.severity[f.severity]}</span>
                {#if f.new}<span class="tag new">{STRINGS.newTag}</span>{/if}
                {#if review.reason(f) !== null}<span class="tag">{STRINGS.acceptedTag}</span>{/if}
                {#if offBoard(f.where)}<span class="tag sch-only">{STRINGS.schematicOnly}</span>{/if}
                <span class="msg">{f.message}</span>
                <span class="muted small block">{x.check.title}{place(f.where) ? ` · ${place(f.where)}` : ""}</span>
              </span>
            </button>
          </li>
        {/each}
      </ol>
      {#if !review.visible.length}
        <p id="no-findings" class="muted">
          {review.numbered.length ? STRINGS.hidden : passed ? STRINGS.allPassed : review.storedRows.some((r) => r.status === "skipped" || r.status === "notrun" || !r.status) ? STRINGS.noFindings : STRINGS.unknown}
        </p>
      {/if}
    {/if}
    <GroupTables />
  {/if}
</section>

<style>
  .review-list { overflow: auto; min-width: 0; min-height: 0; padding: 8px 12px 16px; background: var(--panel);
    border-right: 1px solid var(--line); }
  .review-list > * + * { margin-top: 8px; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); padding-top: 8px; }
  .small { font-size: 12px; }
  .block { display: block; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; }
  .exports { align-items: center; }
  .exports a { display: inline-flex; align-items: center; min-height: var(--target); padding: 0 8px; border: 1px solid var(--line);
    border-radius: 6px; color: var(--text); font-size: 12px; text-decoration: none; }
  .exports a:hover { border-color: var(--accent); }
  #counts { display: flex; flex-wrap: wrap; gap: 4px; }
  .badge { font-size: 11px; border: 1px solid var(--line); border-radius: 12px; padding: 1px 8px; color: var(--muted); }
  .badge.fail, .label.fail { color: var(--fail); }
  .badge.warn, .label.warn { color: var(--warn); }
  .badge.pass, .label.pass { color: var(--pass); }
  .badge.info, .label.info { color: var(--info); }
  #groups { display: flex; flex-direction: column; gap: 2px; }
  #groups button { justify-content: flex-start; background: none; border-color: transparent; }
  #groups button[aria-pressed="true"] { border-color: var(--accent); }
  .name { flex: 1; text-align: left; }
  .label { font-size: 12px; white-space: nowrap; }
  #group-summary { font-size: 13px; overflow-wrap: anywhere; }
  .check { display: flex; gap: 8px; padding: 6px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
  .check > div { min-width: 0; flex: 1; }
  .need { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; color: var(--prov-missing); font-size: 12px; }
  summary { min-height: var(--target); display: list-item; align-content: center; cursor: pointer; }
  pre { overflow: auto; max-height: 240px; font: 11px var(--mono); }
  fieldset { border: 0; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 0 12px; }
  fieldset label { display: flex; align-items: center; gap: 6px; min-height: var(--target); cursor: pointer; font-size: 13px; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  ol { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
  .finding { width: 100%; justify-content: flex-start; align-items: flex-start; text-align: left; gap: 8px; }
  .finding[aria-current] { border-color: var(--accent); background: #24201a; }
  .finding > span:last-child { min-width: 0; overflow-wrap: anywhere; }
  .num { flex: none; min-width: 24px; border: 1.5px solid; border-radius: 4px; text-align: center; font-size: 11px; }
  .sev-error .num, .sev-error .sev { color: var(--fail); }
  .sev-warning .num, .sev-warning .sev { color: var(--warn); }
  .sev-info .num, .sev-info .sev { color: var(--info); }
  .sev-info .num { border-radius: 12px; }
  .sev { font-size: 11px; text-transform: uppercase; margin-right: 4px; }
  .tag { font-size: 11px; border: 1px solid var(--line); border-radius: 4px; padding: 0 4px; margin-right: 4px; color: var(--muted); }
  .tag.new { color: var(--cmp-new); }
  .msg { display: block; }
</style>
