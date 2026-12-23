<script lang="ts">
  // Every heatsink as a table: those parts are mounted on and those cuprum.toml declares.
  import { getPath, P } from "../../settings/draft";
  import type { Cell } from "../../settings/grid";
  import { spec } from "../../settings/schema";
  import { settings } from "../../settings/store.svelte";
  import DataGrid from "./DataGrid.svelte";

  const STRINGS = {
    title: "Heatsinks",
    name: "Heatsink",
    theta: "θsa (K/W)",
    parts: "Parts",
    none: "No heatsinks. Tick Heatsink on a part in the Parts tab.",
    why: (name: string) => `heatsink '${name}' to ambient`,
  };
  const COLUMNS = [{ key: "name", label: STRINGS.name }, { key: "theta_sa", label: STRINGS.theta }, { key: "parts", label: STRINGS.parts }];

  // parts on each heatsink, as the draft says it
  const on = $derived.by(() => {
    const out = new Map<string, string[]>(Object.keys(settings.draft.heatsinks).map((name) => [name, []]));
    for (const p of settings.config!.parts) {
      if ((getPath(settings.draft, ["parts", p.ref, "heatsink"]) ?? p.heatsink.value) !== true) continue;
      const name = (getPath(settings.draft, ["parts", p.ref, "sink"]) as string | undefined) || p.ref;
      out.set(name, [...(out.get(name) ?? []), p.ref]);
    }
    return out;
  });
  const rows = $derived([...on.keys()].sort((a, b) => a.localeCompare(b, undefined, { numeric: true })));

  function cell(name: string, key: string): Cell {
    if (key === "name") return { text: name };
    if (key === "parts") return { text: (on.get(name) ?? []).join(", ") };
    const info = spec("TomlHeatsinkSettings", key);
    return {
      type: { ...info, kind: "number" }, path: ["heatsinks", name, key], errorPath: P.heatsink(name, key), help: info.description,
      state: settings.config!.heatsinks.find((h) => h.name === name)?.theta_sa
        ?? { value: null, source: "missing", why: STRINGS.why(name) },
    };
  }
</script>

<DataGrid name="heatsinks" label={STRINGS.title} columns={COLUMNS} {rows} {cell} empty={STRINGS.none}>
  {#snippet first(name)}<span class="mono">{name}</span>{/snippet}
</DataGrid>
