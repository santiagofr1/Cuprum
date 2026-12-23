<script lang="ts">
  // The loads of the power tree as a table; they are added and removed in the Power tree tab.
  import type { Board } from "../../api/client";
  import { P } from "../../settings/draft";
  import type { Cell, CellType } from "../../settings/grid";
  import { spec } from "../../settings/schema";
  import { settings } from "../../settings/store.svelte";
  import { fieldState } from "../../settings/tree";
  import DataGrid from "./DataGrid.svelte";
  import Errors from "./Errors.svelte";

  const STRINGS = {
    title: "Loads",
    load: "Load",
    supply: "Supply pads",
    ground: "Ground pads",
    amps: "Current (A)",
    vmin: "V min",
    tolerance: "Tolerance ± %",
    none: "No loads. Add one in the Power tree tab.",
    hint: "Pads as REF.NUM separated by spaces. A current per scenario is written idle=0.5; full=2.",
  };
  const COLUMNS = [
    { key: "name", label: STRINGS.load }, { key: "supply", label: STRINGS.supply }, { key: "ground", label: STRINGS.ground },
    { key: "amps", label: STRINGS.amps }, { key: "v_min", label: STRINGS.vmin }, { key: "tolerance_pct", label: STRINGS.tolerance },
  ];

  let { board }: { board: Board } = $props();

  const pads = $derived.by(() => {
    const nets = new Map(board.nets.map((n) => [n.code, n.name]));
    return new Map(board.pads.map((p) => [p.id, nets.get(p.net) ?? ""]));
  });
  const rows = $derived(Object.keys(settings.draft.loads));
  const tree = $derived(settings.tree ?? settings.config!.tree);

  function cell(name: string, key: string): Cell {
    if (key === "name") return { text: name };
    const info = spec("TomlLoadSettings", key);
    const type: CellType = key === "amps" ? { kind: "amps" }
      : info.type === "array" ? { kind: "pads", netOf: (id) => pads.get(id) } : { ...info, kind: "number" };
    return {
      type, path: ["loads", name, key], errorPath: P.load(name, key), help: info.description,
      state: fieldState("load", name, key, settings.draft, tree, settings.config!.regulators).state,
    };
  }
</script>

<p class="muted small">{STRINGS.hint}</p>
<DataGrid name="loads" label={STRINGS.title} columns={COLUMNS} {rows} {cell} empty={STRINGS.none}>
  {#snippet first(name)}
    <span class="mono">{name}</span>
    <Errors path="loads.{name}" />
  {/snippet}
</DataGrid>
