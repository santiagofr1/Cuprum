<script lang="ts">
  // Kind and highest voltage of every net; clicking a row selects the net on the board.
  import { untrack } from "svelte";
  import { getPath, P } from "../../settings/draft";
  import type { Cell } from "../../settings/grid";
  import { spec } from "../../settings/schema";
  import { settings } from "../../settings/store.svelte";
  import DataGrid from "./DataGrid.svelte";
  import HiddenMarks from "./HiddenMarks.svelte";

  const STRINGS = {
    title: "Nets",
    filter: "Filter nets…",
    onlyPower: "power and analog only",
    net: "Net",
    kind: "Kind",
    vmax: "V max",
    none: "No net matches",
    low: (v: number) => `can reach ${v} V`,
    kinds: { power: "power", ground: "ground", switching: "switching", analog: "analog",
      highspeed: "high speed", signal: "signal" } as Record<string, string>,
  };
  const SHOWN = ["power", "analog", "switching"];
  const COLUMNS = [{ key: "name", label: STRINGS.net }, { key: "kind", label: STRINGS.kind }, { key: "v_max", label: STRINGS.vmax }];

  let text = $state("");
  let only = $state(true);
  let selected = $state("");

  const byName = $derived(new Map(settings.config!.nets.map((n) => [n.name, n])));
  const rows = $derived.by(() => {
    const nets = settings.config!.nets, wanted = text.trim().toLowerCase(), power = only;
    // a row does not leave the list while its kind is being edited
    return untrack(() => nets.filter((n) => {
      const kind = (getPath(settings.draft, ["nets", n.name, "kind"]) ?? n.kind.value) as string;
      return (!power || SHOWN.includes(kind)) && (!wanted || n.name.toLowerCase().includes(wanted));
    }).map((n) => n.name));
  });

  function cell(name: string, key: string): Cell {
    const n = byName.get(name);
    if (key === "name" || !n) return { text: name };
    const info = spec("TomlNetSettings", key);
    return {
      type: info.enum ? { kind: "enum", options: info.enum, labels: STRINGS.kinds } : { ...info, kind: "number" },
      path: ["nets", name, key], state: n[key as "kind" | "v_max"], errorPath: P.net(name, key), help: info.description,
    };
  }

  function select(name: string) {
    selected = name;
    settings.selectNet(name);
  }
</script>

<div class="toolbar">
  <input type="search" class="filter" aria-label={STRINGS.filter} placeholder={STRINGS.filter} bind:value={text} />
  <label class="inline"><input type="checkbox" bind:checked={only} />{STRINGS.onlyPower}</label>
</div>
<DataGrid name="nets" label={STRINGS.title} columns={COLUMNS} {rows} {cell} empty={STRINGS.none}
  rowClass={(name) => selected === name && "sel"} rowAttrs={(name) => ({ "data-net": name })} onrow={select}>
  {#snippet first(name)}
    {const n = $derived(byName.get(name))}
    <button type="button" tabindex="-1" class="rowname mono" title={name}>{name}</button>
    {#if n?.v_low}<div class="msg err small v-low" title={n.v_low.why}>{STRINGS.low(n.v_low.value)}</div>{/if}
    <HiddenMarks table={["nets", name]} keys={["v_min", "moves_with", "pair"]} tabindex={-1} />
  {/snippet}
</DataGrid>
