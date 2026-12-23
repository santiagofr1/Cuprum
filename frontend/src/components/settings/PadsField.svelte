<script lang="ts">
  // A list of pads of one net: chips to remove them, picking on the board and a search over the pads.
  import { onMount } from "svelte";
  import type { Board, Pad } from "../../api/client";
  import type { ClickInfo } from "../../board/types";
  import { confirmValue, fieldView, getPath, setPath, unsetPath, type Path, type State } from "../../settings/draft";
  import { spec, type TableName } from "../../settings/schema";
  import { settings } from "../../settings/store.svelte";
  import ProvenanceChip from "../ProvenanceChip.svelte";
  import Errors from "./Errors.svelte";

  const STRINGS = {
    pick: "Pick on board",
    done: "Done picking",
    hint: "Click pads to add or remove them (Esc to finish).",
    notPad: "There is no pad there. Click a pad.",
    wrongNet: (pad: string, net: string, want: string) => `Pad ${pad} is on net "${net}", not "${want}". Ignored.`,
    search: "Search pads…",
    remove: "Remove pad",
    noNet: "no net",
  };

  let { board, path, table, field, state: given }: {
    board: Board;
    path: Path;
    table: TableName;
    field: string;
    state: State;
  } = $props();

  let picking = $state(false);
  let message = $state("");
  let text = $state("");

  const pads = $derived((getPath(settings.draft, path) as string[] | undefined) ?? []);
  const view = $derived(fieldView(settings.draft, settings.config?.declared ?? {}, path, given));
  const names = $derived(new Map(board.nets.map((n) => [n.code, n.name])));
  const netOf = (p: Pad | undefined) => (p && names.get(p.net)) || STRINGS.noNet;
  const netOfId = (id: string) => netOf(board.pads.find((p) => p.id === id));
  const found = $derived.by(() => {
    const wanted = text.trim().toLowerCase();
    if (!wanted) return [];
    const all = new Map(board.pads.map((p) => [p.id, `${p.id} · ${netOf(p)}`]));
    const net = pads.length ? netOfId(pads[0]) : null;
    return [...all].filter(([id, label]) => !pads.includes(id) && label.toLowerCase().includes(wanted) &&
      (net === null || netOfId(id) === net))
      .sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true })).slice(0, 12);
  });

  function put(next: string[]) {
    if (next.length) setPath(settings.draft, path, next);
    else unsetPath(settings.draft, path);
  }

  function toggle(id: string) {
    message = "";
    if (pads.includes(id)) put(pads.filter((p) => p !== id));
    else if (pads.length && netOfId(id) !== netOfId(pads[0])) message = STRINGS.wrongNet(id, netOfId(id), netOfId(pads[0]));
    else put([...pads, id]);
  }

  function clicked(info: ClickInfo) {
    if (info.kind === "pad") toggle(info.pad!);
    else message = STRINGS.notPad;
  }

  $effect(() => {
    const drawing = settings.drawing;
    if (!picking || !drawing) return;
    drawing.setPicker(clicked);
    return () => drawing.setPicker(null);
  });

  const confirm = () => confirmValue(settings.draft, path, given);
  onMount(() => {
    settings.confirmers.add(confirm);
    return () => settings.confirmers.delete(confirm);
  });
  const errorPath = $derived(path.join("."));
</script>

<svelte:window onkeydown={(e) => { if (e.key === "Escape" && picking) { picking = false; message = ""; } }} />

<div class={["pads", { "has-err": settings.errorsAt(errorPath).length }]} data-path={errorPath}>
  <div class="chips">
    {#each pads as id (id)}
      <span class="pad-chip mono" data-pad={id} title={netOfId(id)}>{id}
        <button type="button" class="x" aria-label="{STRINGS.remove} {id}" onclick={() => put(pads.filter((p) => p !== id))}>×</button>
      </span>
    {/each}
    <ProvenanceChip source={view.source} why={view.why} help={spec(table, field).description} label={field} onconfirm={confirm} />
  </div>
  <div class="btns">
    <button type="button" class={["pick", { on: picking }]} aria-pressed={picking}
      onclick={() => { picking = !picking; message = ""; }}>{picking ? STRINGS.done : STRINGS.pick}</button>
  </div>
  <div class="small" role="status">{message || (picking ? STRINGS.hint : "")}</div>
  <input type="search" class="wide" aria-label="{STRINGS.search} {field}" placeholder={STRINGS.search} bind:value={text} />
  {#if found.length}
    <div class="found">
      {#each found as [id, label] (id)}
        <button type="button" class="mono small" data-add={id} onclick={() => { toggle(id); text = ""; }}>{label}</button>
      {/each}
    </div>
  {/if}
  <Errors path={errorPath} />
</div>

<style>
  .pads { display: flex; flex-direction: column; gap: 4px; }
  .pad-chip { display: inline-flex; align-items: center; gap: 4px; border: 1px solid var(--line); border-radius: 6px; padding-left: 8px; }
  .pad-chip button { background: none; border: 0; }
  .found { display: flex; flex-direction: column; gap: 2px; }
  .found button { justify-content: flex-start; }
</style>
