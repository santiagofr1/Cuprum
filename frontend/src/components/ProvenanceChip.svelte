<script lang="ts" module>
  let ids = 0;
</script>

<script lang="ts">
  const STRINGS = {
    sources: {
      declared: "declared", field: "schematic field", proposed: "proposed", inferred: "inferred",
      default: "default", missing: "missing", "what-if": "what-if",
    } as Record<string, string>,
    confirm: "Confirm",
  };

  let { source, why = "", help = "", label = "", tabindex, onconfirm }: {
    source: string;
    why?: string;
    help?: string;
    label?: string;
    tabindex?: number;
    onconfirm?: () => void;
  } = $props();

  const id = `prov-${++ids}`;
  let chip: HTMLElement;
  let tip = $state.raw<HTMLElement>();
  let hovered = $state(false);
  let focused = $state(false);
  const open = $derived(hovered || focused);
  const name = $derived(STRINGS.sources[source] ?? source);
  const confirmable = $derived((source === "proposed" || source === "inferred") && !!onconfirm);

  // fixed, so the scrolling panel does not cut it
  $effect(() => {
    if (!open || !tip) return;
    const r = chip.getBoundingClientRect();
    tip.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - tip.offsetWidth - 8))}px`;
    const below = r.bottom + 6;
    tip.style.top = `${below + tip.offsetHeight > window.innerHeight ? r.top - tip.offsetHeight - 6 : below}px`;
  });
</script>

<span class="prov">
  <button type="button" class="chip src-{source}" data-source={source} aria-describedby={id} bind:this={chip} {tabindex}
    onpointerenter={() => (hovered = true)} onpointerleave={() => (hovered = false)}
    onfocus={() => (focused = true)} onblur={() => (focused = false)}
    onkeydown={(e) => { if (e.key === "Escape") focused = hovered = false; }}>{name}</button>
  <span {id} role="tooltip" class={["why-tip", { open }]} bind:this={tip}>
    <strong>{name}</strong>{why ? `: ${why}` : ""}{#if help}<br />{help}{/if}
  </span>
  {#if confirmable}
    <button type="button" class="confirm" {tabindex} aria-label="{STRINGS.confirm} {label}" onclick={onconfirm}>{STRINGS.confirm}</button>
  {/if}
</span>

<style>
  .prov { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px; }
  .chip {
    min-height: 24px; min-width: 0; padding: 0 8px; border-radius: 12px; background: none; font-size: 11px; cursor: help;
    border: 1px solid var(--c); color: var(--c); white-space: nowrap;
  }
  .chip:hover:not(:disabled) { border-color: var(--c); }
  .src-declared { --c: var(--prov-declared); }
  .src-inferred { --c: var(--prov-inferred); }
  .src-proposed { --c: var(--prov-proposed); border-style: dashed; }
  .src-field { --c: var(--prov-field); }
  .src-default { --c: var(--prov-default); }
  .src-missing { --c: var(--prov-missing); }
  .src-what-if { --c: var(--whatif); border-style: double; border-width: 3px; }
  .confirm { padding: 4px 8px; font-size: 12px; }
  .why-tip {
    position: fixed; z-index: 20; max-width: 280px; visibility: hidden; background: #000; border: 1px solid var(--line);
    border-radius: 6px; padding: 6px 10px; font-size: 12px; color: var(--text); text-align: left; white-space: normal;
    pointer-events: none; font-weight: 400;
  }
  .why-tip.open { visibility: visible; }
</style>
