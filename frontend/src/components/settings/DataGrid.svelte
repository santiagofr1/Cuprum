<script lang="ts">
  // A table edited like a spreadsheet (#91): an ARIA grid with one active cell, ranges, copy and paste as tab-separated
  // text, and sort and filter per column. The first column names the row; the values go to the draft.
  import { untrack, type Snippet } from "svelte";
  import { confirmValue } from "../../settings/draft";
  import {
    bounds, clampPos, editable, filterRows, inside, move, nextSort, parseTsv, pasteTargets, single, sortRows, tabTo,
    toTsv, type Cell, type Pos, type Selection, type Sort,
  } from "../../settings/grid";
  import { settings } from "../../settings/store.svelte";
  import GridCell, { applyText, cellError, cellText, cellView, clearError } from "./GridCell.svelte";

  const STRINGS = {
    filter: (column: string) => `Filter column ${column}`,
    pasted: (n: number, refused: number, skipped: number) =>
      [`Pasted ${n} ${n === 1 ? "cell" : "cells"}`,
        refused ? `${refused} not applied (see the cells)` : "",
        skipped ? `${skipped} read-only or outside the table` : ""].filter(Boolean).join("; "),
    refused: (n: number) => `${n} ${n === 1 ? "cell has a value that was" : "cells have values that were"} not applied`,
    keys: "Arrows move, Shift selects, Enter or F2 edits, Escape undoes, Space reaches the buttons of a cell, " +
      "Ctrl+Enter confirms, copy and paste work with spreadsheets.",
  };

  let { name, label, columns, rows, cell, empty, rowClass, rowAttrs, onrow, first, extra, detail }: {
    name: string;
    label: string;
    columns: { key: string; label: string; title?: string }[];
    rows: string[];
    cell: (row: string, key: string) => Cell;
    empty: string;
    rowClass?: (row: string) => unknown;
    rowAttrs?: (row: string) => Record<string, string>;
    onrow?: (row: string) => void;
    /** The content of the first column. */
    first: Snippet<[string]>;
    /** More under the control of a cell. */
    extra?: Snippet<[string, string]>;
    /** Table rows under each row. */
    detail?: Snippet<[string]>;
  } = $props();

  let sort = $state.raw<Sort | null>(null);
  const filters = $state<Record<string, string>>({});

  const shownText = (row: string, key: string) => {
    const c = cell(row, key);
    if (!editable(c)) return c.text;
    const text = cellText(c);
    return c.type.kind === "enum" ? `${text} ${c.type.labels[text] ?? ""}` : text;
  };
  const sortValue = (row: string, key: string) => {
    const c = cell(row, key);
    if (!editable(c)) return c.sort !== undefined ? c.sort : c.text;
    const value = cellView(c).value;
    return c.type.kind === "enum" ? (c.type.labels[String(value)] ?? value) : value;
  };

  // only a change of rows, sort or filter moves rows: not an edit of a value they depend on
  const view = $derived.by(() => {
    const all = rows, by = sort, wanted = { ...filters };
    return untrack(() => {
      const kept = filterRows(all, wanted, shownText);
      return by ? sortRows(kept, (row) => sortValue(row, by.key), by.dir) : kept;
    });
  });

  let sel = $state.raw<Selection>(single({ r: 0, c: 0 }));
  let dragging = false;
  let message = $state("");
  let table: HTMLTableElement;
  $effect(() => {
    const n = view.length;
    untrack(() => (sel = single(clampPos(sel.focus, n, columns.length))));
  });
  const refused = $derived(view.reduce((n, row) => n + columns.filter((col) => {
    const c = cell(row, col.key);
    return editable(c) && cellError(c);
  }).length, 0));

  const cellAt = (p: Pos) => cell(view[p.r], columns[p.c].key);
  const tdAt = (p: Pos) => table.querySelector<HTMLElement>(`[data-cell="${p.r}:${p.c}"]`);
  const isText = (node: EventTarget | null): node is HTMLInputElement => node instanceof HTMLInputElement && node.type === "text";
  const editing = (node: EventTarget | null) => isText(node) || node instanceof HTMLSelectElement;
  /** The cell of the grid that holds `node`: detail rows are not part of the grid. */
  function posOf(node: EventTarget | null): Pos | null {
    const td = node instanceof Element ? node.closest<HTMLElement>("[data-cell]") : null;
    if (!td || !table.contains(td)) return null;
    const [r, c] = td.dataset.cell!.split(":").map(Number);
    return { r, c };
  }
  const same = (a: Pos, b: Pos) => a.r === b.r && a.c === b.c;

  function go(next: Selection) {
    sel = next;
    tdAt(next.focus)?.focus();
  }

  function selected(): { p: Pos; c: Cell }[] {
    const b = bounds(sel), out = [];
    for (let r = b.r0; r <= b.r1; r++) for (let c = b.c0; c <= b.c1; c++) out.push({ p: { r, c }, c: cellAt({ r, c }) });
    return out;
  }

  /** Into the control of a cell; `keepCaret` leaves the text unselected. */
  function edit(p: Pos, keepCaret = false): void {
    const control = tdAt(p)?.querySelector<HTMLInputElement | HTMLSelectElement>(".field input, .field select");
    if (!control) return;
    control.focus();
    if (isText(control)) {
      if (keepCaret) control.setSelectionRange(control.value.length, control.value.length);
      else control.select();
    }
  }

  function toggle(p: Pos) {
    tdAt(p)?.querySelector<HTMLInputElement>(".field input[type=checkbox]")?.click();
  }

  function keydown(e: KeyboardEvent) {
    const p = posOf(e.target);
    if (!p) return;
    const target = e.target as HTMLElement, rowsN = view.length, colsN = columns.length;
    const onCell = target.matches("[data-cell]"), inControl = editing(target);
    const done = () => {
      e.preventDefault();
      e.stopPropagation();
    };
    if (e.key === "Tab") {
      const next = tabTo(p, e.shiftKey, rowsN, colsN);
      if (next) {
        done();
        go(single(next));
      }
      return;
    }
    if (inControl) {
      if (e.key === "Enter") {
        done();
        go(move(single(p), 1, 0, false, rowsN, colsN));
      } else if (e.key === "Escape") {
        done();
        go(single(p));
      }
      return;
    }
    if (e.key === "Escape") {
      if (!onCell || !same(sel.anchor, sel.focus)) {
        done();
        go(single(p));
      }
      return;
    }
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      done();
      for (const { c } of selected()) {
        if (!editable(c)) continue;
        const { source } = cellView(c);
        if (source !== "proposed" && source !== "inferred") continue;
        clearError(c);
        confirmValue(settings.draft, c.path, c.state);
      }
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
      done();
      go({ anchor: { r: 0, c: 0 }, focus: { r: rowsN - 1, c: colsN - 1 } });
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const buttons = [...tdAt(p)!.querySelectorAll<HTMLButtonElement>("button")];
    const steps: Record<string, [number, number]> = {
      ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1], Home: [0, -colsN], End: [0, colsN],
    };
    if (e.key in steps) {
      done();
      const [dr, dc] = steps[e.key];
      if (!onCell && target.tagName === "BUTTON" && dc) {
        buttons[(buttons.indexOf(target as HTMLButtonElement) + Math.sign(dc) + buttons.length) % buttons.length]?.focus();
      } else go(move(sel, dr, dc, e.shiftKey, rowsN, colsN));
      return;
    }
    if (!onCell) return; // a button or a checkbox keeps its own keys
    const c = cellAt(p);
    if (e.key === "Delete" || e.key === "Backspace") {
      done();
      for (const s of selected()) if (editable(s.c)) applyText(s.c, "");
    } else if (e.key === "Enter" || e.key === "F2") {
      done();
      if (!editable(c)) buttons[0]?.click();
      else if (c.type.kind === "boolean") toggle(p);
      else edit(p, e.key === "F2");
    } else if (e.key === " ") {
      done();
      if (editable(c) && c.type.kind === "boolean") toggle(p);
      else buttons[0]?.focus();
    } else if (e.key.length === 1 && editable(c) && c.type.kind !== "boolean") {
      edit(p); // the key itself then types into the control, replacing what was there
    }
  }

  function focusin(e: FocusEvent) {
    const p = posOf(e.target);
    if (p && !same(p, sel.focus)) sel = single(p);
  }

  function mousedown(e: MouseEvent, p: Pos) {
    const target = e.target as HTMLElement;
    if (e.button !== 0 || (isText(target) && document.activeElement === target)) return;
    sel = e.shiftKey ? { anchor: sel.anchor, focus: p } : single(p);
    dragging = true;
    if (target.closest("button, select, label")) return;
    e.preventDefault(); // not a text selection, and one click on a text control selects its cell
    tdAt(p)?.focus();
  }

  function mouseup() {
    if (dragging && !same(sel.anchor, sel.focus)) tdAt(sel.focus)?.focus();
    dragging = false;
  }

  // the clipboard events go to the body when a cell without text is focused
  function copy(e: ClipboardEvent) {
    if (!posOf(document.activeElement) || editing(document.activeElement)) return;
    const b = bounds(sel);
    const block = view.slice(b.r0, b.r1 + 1).map((row) => columns.slice(b.c0, b.c1 + 1).map((col) => {
      const c = cell(row, col.key);
      return editable(c) ? cellText(c) : c.text;
    }));
    e.clipboardData!.setData("text/plain", toTsv(block));
    e.preventDefault();
  }

  function paste(e: ClipboardEvent) {
    const p = posOf(document.activeElement);
    if (!p) return;
    const text = e.clipboardData!.getData("text/plain");
    // one value pasted into a control being edited is the control's
    if (editing(document.activeElement) && !/[\t\n]/.test(text.replace(/\r?\n$/, ""))) return;
    e.preventDefault();
    if (editing(document.activeElement)) go(single(p));
    const { cells, outside } = pasteTargets(parseTsv(text), sel, view.length, columns.length);
    let pasted = 0, bad = 0, skipped = outside;
    for (const target of cells) {
      const c = cellAt(target);
      if (!editable(c)) skipped++;
      else if (applyText(c, target.text)) pasted++;
      else bad++;
    }
    const last = cells.at(-1);
    if (last) sel = { anchor: { r: bounds(sel).r0, c: bounds(sel).c0 }, focus: { r: last.r, c: last.c } };
    if (last) tdAt(sel.focus)?.focus();
    message = STRINGS.pasted(pasted, bad, skipped);
  }
</script>

<svelte:window onmouseup={mouseup} oncopy={copy} onpaste={paste} />

<!-- the grid role makes the table interactive; its keys are handled for all cells at once -->
<!-- svelte-ignore a11y_no_noninteractive_element_to_interactive_role -->
<table class="grid {name}" role="grid" aria-label={label} aria-multiselectable="true" title={STRINGS.keys}
  bind:this={table} onkeydown={keydown} onfocusin={focusin}>
  <thead>
    <tr>
      {#each columns as col (col.key)}
        <th scope="col" title={col.title} aria-sort={sort?.key !== col.key ? "none" : sort.dir === 1 ? "ascending" : "descending"}>
          <button type="button" class="sort" onclick={() => (sort = nextSort(sort, col.key))}>
            {col.label}<span aria-hidden="true">{sort?.key !== col.key ? "" : sort.dir === 1 ? " ↑" : " ↓"}</span>
          </button>
        </th>
      {/each}
    </tr>
    <tr class="filters">
      {#each columns as col (col.key)}
        <th><input type="search" class="colfilter" aria-label={STRINGS.filter(col.label)} bind:value={filters[col.key]} /></th>
      {/each}
    </tr>
  </thead>
  <tbody>
    {#each view as row, r (row)}
      <tr class={["pick", rowClass?.(row) as string]} {...rowAttrs?.(row)} onclick={() => onrow?.(row)}>
        {#each columns as col, c (col.key)}
          {const value = $derived(cell(row, col.key))}
          <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
          <td role="gridcell" data-cell="{r}:{c}" data-col={col.key} data-ref={row}
            class={[{ name: c === 0, range: inside(sel, r, c) }, col.key === "temp" && "temp mono muted"]}
            tabindex={sel.focus.r === r && sel.focus.c === c ? 0 : -1} aria-selected={inside(sel, r, c)}
            aria-readonly={!editable(value)} title={editable(value) ? undefined : value.title}
            onmousedown={(e) => mousedown(e, { r, c })}
            onmouseenter={() => { if (dragging) sel = { anchor: sel.anchor, focus: { r, c } }; }}
            ondblclick={() => edit({ r, c }, true)}>
            {#if c === 0}{@render first(row)}
            {:else if editable(value)}
              <GridCell cell={value} label="{col.label} {row}" />
              {@render extra?.(row, col.key)}
            {:else}{value.text}{/if}
          </td>
        {/each}
      </tr>
      {@render detail?.(row)}
    {:else}
      <tr><td colspan={columns.length} class="muted">{empty}</td></tr>
    {/each}
  </tbody>
</table>
<div class="grid-status small muted" role="status">
  {message}{#if refused}<span class="bad">{message ? " · " : ""}{STRINGS.refused(refused)}</span>{/if}
</div>

<style>
  .sort { min-width: 0; padding: 0; justify-content: flex-start; background: none; border: 0; color: inherit; font: inherit; }
  .filters th { padding: 0 4px 4px; }
  .colfilter { width: 100%; min-width: 0; }
  .grid-status { position: sticky; bottom: -12px; background: var(--panel); }
  td.range { background: #1e2430; }
  td:focus { outline: 2px solid var(--accent); outline-offset: -2px; }
  .bad { color: var(--fail); }
</style>
