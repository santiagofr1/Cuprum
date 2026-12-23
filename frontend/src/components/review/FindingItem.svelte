<script lang="ts">
  // One finding as the Review step and the report list it: its number, severity, message and where it is. The button
  // shows it on the board.
  import type { Snippet } from "svelte";
  import type { Finding } from "../../review/logic";

  const STRINGS = {
    severity: { error: "error", warning: "warning", info: "note" },
    newTag: "new",
    acceptedTag: "accepted",
    schematicOnly: "schematic only",
  };

  let { n, finding, check, accepted = false, offBoard = false, current = false, onclick, tags }: {
    n: number;
    finding: Finding;
    check: string;
    accepted?: boolean;
    offBoard?: boolean;
    current?: boolean;
    onclick: () => void;
    tags?: Snippet;
  } = $props();

  const place = $derived([finding.where.layer, finding.where.net].filter(Boolean).join(" · "));
</script>

<button type="button" class="finding sev-{finding.severity}" data-id={finding.id} title={finding.id ? `id ${finding.id}` : undefined}
  aria-current={current ? "true" : undefined} {onclick}>
  <span class="num mono">{n}</span>
  <span class="text">
    <span class="sev">{STRINGS.severity[finding.severity]}</span>
    {#if finding.new}<span class="tag new">{STRINGS.newTag}</span>{/if}
    {#if accepted}<span class="tag">{STRINGS.acceptedTag}</span>{/if}
    {#if offBoard}<span class="tag sch-only">{STRINGS.schematicOnly}</span>{/if}
    <span class="msg">{finding.message}</span>
    <span class="muted where">{check}{place ? ` · ${place}` : ""}</span>
    {@render tags?.()}
  </span>
</button>

<style>
  .finding { width: 100%; justify-content: flex-start; align-items: flex-start; text-align: left; gap: 8px; }
  .finding[aria-current] { border-color: var(--accent); background: #24201a; }
  .text { display: block; min-width: 0; overflow-wrap: anywhere; }
  .num { flex: none; min-width: 24px; border: 1.5px solid; border-radius: 4px; text-align: center; font-size: 11px; }
  .sev-error .num, .sev-error .sev { color: var(--fail); }
  .sev-warning .num, .sev-warning .sev { color: var(--warn); }
  .sev-info .num, .sev-info .sev { color: var(--info); }
  .sev-info .num { border-radius: 12px; }
  .sev { font-size: 11px; text-transform: uppercase; margin-right: 4px; }
  .tag { font-size: 11px; border: 1px solid var(--line); border-radius: 4px; padding: 0 4px; margin-right: 4px; color: var(--muted); }
  .tag.new { color: var(--cmp-new); }
  .msg { display: block; }
  .where { display: block; font-size: 12px; }
</style>
