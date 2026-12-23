<script lang="ts">
  // The proposed values of a table that have no control of their own.
  import { onMount, untrack } from "svelte";
  import { getPath, isProposed, unmark, type Path } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import ProvenanceChip from "../ProvenanceChip.svelte";

  const STRINGS = {
    points: (n: number) => `(${n} points)`,
    why: "proposed by an agent or an accepted suggestion: change it, or confirm it and save",
  };

  let { table, keys, tabindex }: { table: Path; keys: string[]; tabindex?: number } = $props();

  const marked = $derived(keys.filter((k) => isProposed(settings.draft, [...table, k])));
  const shown = (key: string) => {
    const value = getPath(settings.draft, [...table, key]);
    return Array.isArray(value) ? STRINGS.points(value.length) : String(value);
  };

  onMount(() => {
    const confirm = () => untrack(() => keys.forEach((k) => unmark(settings.draft, [...table, k])));
    settings.confirmers.add(confirm);
    return () => settings.confirmers.delete(confirm);
  });
</script>

{#each marked as key (key)}
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="hidden-mark small" onclick={(e) => e.stopPropagation()}>
    <span class="mono">{key} {shown(key)}</span>
    <ProvenanceChip source="proposed" why={STRINGS.why} label={key} {tabindex} onconfirm={() => unmark(settings.draft, [...table, key])} />
  </div>
{/each}
