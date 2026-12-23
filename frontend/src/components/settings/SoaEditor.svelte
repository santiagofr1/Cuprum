<script lang="ts">
  // Points of the DC safe operating area of a transistor.
  import { untrack } from "svelte";
  import { getPath, P, setPath, unsetPath } from "../../settings/draft";
  import { keepValue } from "../../settings/inputs";
  import { settings } from "../../settings/store.svelte";
  import Errors from "./Errors.svelte";

  const STRINGS = {
    v: "V",
    a: "A",
    add: "Add point",
    remove: "Remove",
    hint: "Points of the DC SOA line: the part must stay below it at its operating voltage and current.",
  };

  let { ref, soa }: { ref: string; soa: unknown[] } = $props();

  type Cell = number | "";
  const path = $derived(["parts", ref, "soa"]);
  // what is half typed lives here; the draft takes the complete points
  let rows = $state<Cell[][]>(untrack(() =>
    ((getPath(settings.draft, path) ?? soa ?? []) as Cell[][]).map((pt) => [...pt])));

  function commit() {
    const points = rows.filter((r) => Number.isFinite(r[0]) && Number.isFinite(r[1]));
    if (points.length) setPath(settings.draft, path, points.map((r) => [r[0], r[1]]));
    else unsetPath(settings.draft, path);
  }

  const rowPath = (i: number) => P.part(ref, "soa") + (i ? `[${i}]` : "");
</script>

<div class="soa-editor">
  <p class="muted small">{STRINGS.hint}</p>
  {#each rows as row, i (i)}
    <div class="soa-row" data-path={rowPath(i)}>
      {#each [STRINGS.v, STRINGS.a] as unit, k (unit)}
        <input type="number" class="num" min="0" step="any" aria-label="{ref} SOA {unit} {i + 1}" placeholder={unit}
          {@attach keepValue(row[k] === "" ? "" : String(row[k]))}
          oninput={(e) => {
            const t = e.currentTarget.value.trim();
            row[k] = t === "" ? "" : Number(t);
            commit();
          }} />
        <span class="muted">{unit}</span>
      {/each}
      <button type="button" class="x" onclick={() => { rows.splice(i, 1); commit(); }}>{STRINGS.remove}</button>
      <Errors path={rowPath(i)} />
    </div>
  {/each}
  <button type="button" class="soa-add" onclick={() => rows.push(["", ""])}>{STRINGS.add}</button>
</div>
