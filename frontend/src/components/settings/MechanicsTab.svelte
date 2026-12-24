<script lang="ts">
  // What the mechanics checks need: the zones of the enclosure, the screws, the area of each heatsink and the part heights.
  import { P, type State } from "../../settings/draft";
  import type { Cell } from "../../settings/grid";
  import { spec } from "../../settings/schema";
  import { settings } from "../../settings/store.svelte";
  import AreaField from "./AreaField.svelte";
  import DataGrid from "./DataGrid.svelte";
  import Field from "./Field.svelte";

  const STRINGS = {
    zones: "Enclosure zones",
    noZones: "No zone declared: heights are not checked against the enclosure.",
    zoneName: "Name of the zone",
    add: "Add zone",
    remove: "Remove",
    needName: "It needs a name",
    taken: (name: string) => `${name} is already declared`,
    side: "Face",
    sides: { front: "front", back: "back" },
    maxHeight: "Height over the board (mm)",
    area: "Area",
    wholeFace: "absent: the whole face",
    screws: "Screws",
    head: "Screw head or washer (mm)",
    chassis: "Voltage of the screws (V)",
    chassisWhy: "absent: 0 V, chassis grounded",
    holes: "Mounting holes",
    noHoles: "No mounting holes on this board.",
    hole: (ref: string) => `Screw head of ${ref} (mm)`,
    holeWhy: "absent: that of the screws above",
    sinks: "Area under each heatsink",
    noSinks: "No heatsinks. Tick Heatsink on a part in the Parts tab.",
    clear: "Tallest part under it (mm)",
    heights: "Part heights",
    ref: "Part",
    value: "Value",
    face: "Face",
    height: "Height (mm)",
    notSaid: "needed by the check",
    frontWhy: "absent: the front",
    noArea: "absent: the heatsink area is not checked",
  };
  const COLUMNS = [{ key: "name", label: STRINGS.ref }, { key: "value", label: STRINGS.value }, { key: "side", label: STRINGS.face },
    { key: "height_mm", label: STRINGS.height }];
  const NEEDED: State = { value: null, source: "missing", why: STRINGS.notSaid };
  const absent = (why: string): State => ({ value: null, source: "default", why, keep: true });

  let name = $state("");
  let error = $state("");

  const zones = $derived(Object.keys(settings.draft.enclosure));
  const sinks = $derived([...new Set([...settings.config!.heatsinks.map((h) => h.name), ...Object.keys(settings.draft.heatsinks)])]);
  const byRef = $derived(new Map(settings.config!.heights.map((h) => [h.ref, h])));
  const rows = $derived(settings.config!.heights.map((h) => h.ref));

  function add(e: SubmitEvent) {
    e.preventDefault();
    const wanted = name.trim();
    if (!wanted) error = STRINGS.needName;
    else if (settings.draft.enclosure[wanted]) error = STRINGS.taken(wanted);
    else {
      settings.draft.enclosure[wanted] = { side: "front" };
      name = error = "";
    }
  }

  function cell(ref: string, key: string): Cell {
    const row = byRef.get(ref);
    if (!row || key === "name") return { text: ref };
    if (key === "value") return { text: row.value };
    if (key === "side") return { text: row.side };
    const info = spec("TomlPartSettings", key);
    return {
      type: { ...info, kind: "number" }, path: ["parts", ref, key], errorPath: P.part(ref, key), help: info.description,
      state: row.height_mm,
    };
  }
</script>

<h3>{STRINGS.zones}</h3>
{#each zones as zone (zone)}
  <div class="panel-box" data-zone={zone}>
    <div class="row">
      <strong class="mono">{zone}</strong>
      <button type="button" aria-label="{STRINGS.remove} {zone}" onclick={() => delete settings.draft.enclosure[zone]}>
        {STRINGS.remove}
      </button>
    </div>
    <div class="row">
      <span class="lbl">{STRINGS.side}</span>
      <Field table="TomlEnclosureSettings" key="side" label="{STRINGS.side} {zone}" path={["enclosure", zone, "side"]}
        state={NEEDED} choices={STRINGS.sides} optional errorPath={P.zone(zone, "side")} />
    </div>
    <div class="row">
      <span class="lbl">{STRINGS.maxHeight}</span>
      <Field table="TomlEnclosureSettings" key="max_height_mm" label="{STRINGS.maxHeight} {zone}"
        path={["enclosure", zone, "max_height_mm"]} state={NEEDED} errorPath={P.zone(zone, "max_height_mm")} />
    </div>
    <div class="row">
      <span class="lbl">{STRINGS.area}</span>
      <AreaField path={["enclosure", zone, "area"]} errorPath={P.zone(zone, "area")} label="{STRINGS.area} {zone}"
        why={STRINGS.wholeFace} />
    </div>
  </div>
{:else}
  <p class="muted small">{STRINGS.noZones}</p>
{/each}
<form class="row" onsubmit={add}>
  <input type="text" id="zone-name" autocomplete="off" aria-label={STRINGS.zoneName} placeholder={STRINGS.zoneName} bind:value={name} />
  <button type="submit" id="zone-add">{STRINGS.add}</button>
  {#if error}<div class="field-err" role="alert">{error}</div>{/if}
</form>

<h3>{STRINGS.screws}</h3>
<div class="row">
  <span class="lbl">{STRINGS.head}</span>
  <Field table="TomlMountingSettings" key="head_mm" label={STRINGS.head} path={["mounting", "head_mm"]} state={NEEDED}
    errorPath={P.mounting("head_mm")} />
</div>
<div class="row">
  <span class="lbl">{STRINGS.chassis}</span>
  <Field table="TomlMountingSettings" key="chassis_v" label={STRINGS.chassis} path={["mounting", "chassis_v"]}
    state={absent(STRINGS.chassisWhy)} errorPath={P.mounting("chassis_v")} />
</div>

<h3>{STRINGS.holes}</h3>
{#each settings.config!.mounting_holes as hole (hole.ref)}
  <div class="row">
    <span class="lbl">{STRINGS.hole(hole.ref)}</span>
    <Field table="TomlHoleSettings" key="head_mm" label={STRINGS.hole(hole.ref)} path={["holes", hole.ref, "head_mm"]}
      state={absent(STRINGS.holeWhy)} errorPath={P.hole(hole.ref, "head_mm")} />
  </div>
{:else}
  <p class="muted small">{STRINGS.noHoles}</p>
{/each}

<h3>{STRINGS.sinks}</h3>
{#each sinks as sink (sink)}
  <div class="panel-box" data-sink={sink}>
    <strong class="mono">{sink}</strong>
    <div class="row">
      <span class="lbl">{STRINGS.side}</span>
      <Field table="TomlHeatsinkSettings" key="side" label="{STRINGS.side} {sink}" path={["heatsinks", sink, "side"]}
        state={absent(STRINGS.frontWhy)} choices={STRINGS.sides} optional errorPath={P.heatsink(sink, "side")} />
    </div>
    <div class="row">
      <span class="lbl">{STRINGS.area}</span>
      <AreaField path={["heatsinks", sink, "area"]} errorPath={P.heatsink(sink, "area")} label="{STRINGS.area} {sink}"
        why={STRINGS.noArea} />
    </div>
    <div class="row">
      <span class="lbl">{STRINGS.clear}</span>
      <Field table="TomlHeatsinkSettings" key="clear_height_mm" label="{STRINGS.clear} {sink}"
        path={["heatsinks", sink, "clear_height_mm"]} state={NEEDED} errorPath={P.heatsink(sink, "clear_height_mm")} />
    </div>
  </div>
{:else}
  <p class="muted small">{STRINGS.noSinks}</p>
{/each}

<h3>{STRINGS.heights}</h3>
<DataGrid name="heights" label={STRINGS.heights} columns={COLUMNS} {rows} {cell} empty={STRINGS.noZones}>
  {#snippet first(ref)}<span class="mono">{ref}</span>{/snippet}
</DataGrid>
