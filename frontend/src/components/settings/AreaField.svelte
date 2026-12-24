<script lang="ts">
  // A rectangle of the board, typed as "x1, y1, x2, y2" (mm, the coordinates of the board file).
  import { confirmValue, fieldView, setPath, unsetPath, type Path } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import ProvenanceChip from "../ProvenanceChip.svelte";
  import Errors from "./Errors.svelte";

  const STRINGS = { placeholder: "x1, y1, x2, y2", help: "Board coordinates in mm, as KiCad shows them" };

  let { path, errorPath, label, why }: { path: Path; errorPath: string; label: string; why: string } = $props();

  const state = $derived({ value: null, source: "missing", why });
  const view = $derived(fieldView(settings.draft, settings.config?.declared ?? {}, path, state));
  const text = $derived(Array.isArray(view.value) ? view.value.join(", ") : "");

  // on leaving the field: what is being typed is not rewritten; the server says what is wrong with it
  function commit(typed: string) {
    const parts = typed.split(/[\s,;]+/).filter(Boolean).map(Number);
    if (!parts.length) unsetPath(settings.draft, path);
    else setPath(settings.draft, path, parts.map((n) => (Number.isFinite(n) ? n : null)));
  }
</script>

<div class="area" data-path={errorPath}>
  <input type="text" aria-label={label} title={STRINGS.help} placeholder={STRINGS.placeholder} value={text}
    onchange={(e) => commit(e.currentTarget.value)} />
  <ProvenanceChip source={view.source} why={view.why} help={STRINGS.help} {label}
    onconfirm={() => confirmValue(settings.draft, path, state)} />
  <Errors path={errorPath} />
</div>

<style>
  .area { display: inline-flex; flex-direction: column; align-items: flex-start; gap: 4px; min-width: 0; max-width: 100%; }
</style>
