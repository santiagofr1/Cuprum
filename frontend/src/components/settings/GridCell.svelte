<script lang="ts" module>
  import { fieldView, getPath, isProposed, restore, setPath, unsetPath } from "../../settings/draft";
  import { coerce, format, type EditCell } from "../../settings/grid";
  import { settings } from "../../settings/store.svelte";

  export interface Before {
    value: unknown;
    proposed: boolean;
  }

  const errorKey = (cell: EditCell) => JSON.stringify(cell.path);
  export const cellView = (cell: EditCell) =>
    fieldView(settings.draft, settings.config?.declared ?? {}, cell.path, cell.state);
  /** What the cell shows: the text it refused, or its value. */
  export const cellText = (cell: EditCell): string =>
    settings.cellErrors.get(errorKey(cell))?.text ?? format(cellView(cell).value);
  export const cellError = (cell: EditCell): string | undefined => settings.cellErrors.get(errorKey(cell))?.message;
  export const clearError = (cell: EditCell) => settings.cellErrors.delete(errorKey(cell));

  export function snapshot(cell: EditCell): Before {
    const value = getPath(settings.draft, cell.path);
    return { value: value === undefined ? undefined : $state.snapshot(value), proposed: isProposed(settings.draft, cell.path) };
  }

  export function revert(cell: EditCell, before: Before): void {
    clearError(cell);
    restore(settings.draft, cell.path, before.value, before.proposed);
    cell.onchange?.();
  }

  /** Write a typed or pasted text. A refused one stays in the cell with why, and the draft keeps what it had (`before`
   *  while it is being typed: not what an earlier, valid part of it wrote). */
  export function applyText(cell: EditCell, text: string, before?: Before): boolean {
    const result = coerce(text, cell.type);
    if ("error" in result) {
      if (before) revert(cell, before);
      settings.cellErrors.set(errorKey(cell), { text, message: result.error });
      return false;
    }
    clearError(cell);
    if (result.value === undefined) unsetPath(settings.draft, cell.path);
    else setPath(settings.draft, cell.path, result.value);
    cell.onchange?.();
    return true;
  }
</script>

<script lang="ts">
  // One editable cell of a table: its control, where the value comes from and what is wrong with it.
  import { onMount } from "svelte";
  import { confirmValue } from "../../settings/draft";
  import { keepValue } from "../../settings/inputs";
  import ProvenanceChip from "../ProvenanceChip.svelte";
  import Errors from "./Errors.svelte";

  const STRINGS = {
    refused: (why: string) => `${why} (not applied)`,
  };

  let { cell, label }: { cell: EditCell; label: string } = $props();

  const view = $derived(cellView(cell));
  const text = $derived(cellText(cell));
  const error = $derived(cellError(cell));
  let before: Before | undefined;

  function confirm() {
    clearError(cell);
    confirmValue(settings.draft, cell.path, cell.state);
  }

  onMount(() => {
    settings.confirmers.add(confirm);
    return () => settings.confirmers.delete(confirm);
  });

  const pick = (value: string) => (node: HTMLSelectElement) => {
    node.selectedIndex = [...node.options].findIndex((o) => o.value === value);
  };

  function escape(e: KeyboardEvent) {
    if (e.key === "Escape" && before) revert(cell, before);
  }
</script>

<!-- a click in a cell's control does not also pick its row -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class={["field", { "has-err": error || settings.errorsAt(cell.errorPath).length }]} data-path={cell.errorPath}
  onclick={(e) => e.stopPropagation()}>
  {#if cell.type.kind === "enum"}
    <select tabindex="-1" aria-label={label} title={cell.help} {@attach pick(String(view.value ?? ""))}
      onfocus={() => (before = snapshot(cell))} onkeydown={escape}
      onchange={(e) => applyText(cell, e.currentTarget.value)}>
      {#each cell.type.options as option (option)}<option value={option}>{cell.type.labels[option] ?? option}</option>{/each}
    </select>
  {:else if cell.type.kind === "boolean"}
    <label class="box"><input type="checkbox" tabindex="-1" aria-label={label} title={cell.help} checked={view.value === true}
      onchange={(e) => applyText(cell, String(e.currentTarget.checked))} /></label>
  {:else}
    <input type="text" tabindex="-1" class={{ num: cell.type.kind === "number", wide: cell.type.kind === "pads" }}
      inputmode={cell.type.kind === "number" ? "decimal" : undefined} aria-label={label} aria-invalid={!!error}
      title={cell.help} placeholder="—" autocomplete="off" {@attach keepValue(text)}
      onfocus={() => (before = snapshot(cell))} onkeydown={escape}
      oninput={(e) => applyText(cell, e.currentTarget.value, before)}
      onblur={(e) => (e.currentTarget.value = text)} />
  {/if}
  <ProvenanceChip source={view.source} why={view.why} help={cell.help} {label} tabindex={-1} onconfirm={confirm} />
  {#if error}<div class="field-err cell-err" role="alert">{STRINGS.refused(error)}</div>{/if}
  <Errors path={cell.errorPath} />
</div>

<style>
  .field { display: flex; flex-direction: column; align-items: flex-start; gap: 4px; min-width: 0; max-width: 100%; }
  .box { display: inline-flex; align-items: center; justify-content: center; min-width: var(--target); min-height: var(--target); }
</style>
