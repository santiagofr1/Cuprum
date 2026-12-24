<script lang="ts">
  // Temperatures measured on the real board: the thermal map compares them, `cuprum calibrate` fits the model to them.
  import { P, type State } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import Errors from "./Errors.svelte";
  import Field from "./Field.svelte";

  const STRINGS = {
    title: "Measured temperatures",
    note: "Measured on the real board in steady state, at a point (x, y, outer layer) or on top of a part. The thermal map says how far " +
      "it is from each; cuprum calibrate PROJECT --write fits the convection factor to them.",
    none: "No measurement declared.",
    values: {
      temp_c: "Temperature (°C)",
      x: "x (mm)",
      y: "y (mm)",
      layer: "Layer",
      ref: "Or on top of part",
      ambient_c: "Ambient while measuring (°C)",
      scenario: "Scenario",
      source: "Instrument and date",
    },
    needed: "needed: a part, or x, y and layer",
    ambientWhy: "absent: the ambient temperature of the settings",
    scenarioWhy: "absent: main",
    optional: "optional",
    name: "Name of the measurement",
    add: "Add measurement",
    remove: "Remove",
    needName: "It needs a name",
    taken: (name: string) => `${name} is already declared`,
  };
  const VALUES = Object.entries(STRINGS.values);
  const absent = (why: string): State => ({ value: null, source: "default", why, keep: true });
  const ABSENT: Record<string, State> = {
    temp_c: { value: null, source: "missing", why: "needed" },
    x: absent(STRINGS.needed), y: absent(STRINGS.needed), layer: absent(STRINGS.needed), ref: absent(STRINGS.needed),
    ambient_c: absent(STRINGS.ambientWhy), scenario: absent(STRINGS.scenarioWhy), source: absent(STRINGS.optional),
  };

  let name = $state("");
  let error = $state("");

  const names = $derived(Object.keys(settings.draft.measurements));

  function add(e: SubmitEvent) {
    e.preventDefault();
    const wanted = name.trim();
    if (!wanted) error = STRINGS.needName;
    else if (settings.draft.measurements[wanted]) error = STRINGS.taken(wanted);
    else {
      settings.draft.measurements[wanted] = {};
      name = error = "";
    }
  }
</script>

<h3>{STRINGS.title}</h3>
<p class="muted small">{STRINGS.note}</p>
{#each names as point (point)}
  <div class="panel-box" data-measurement={point}>
    <div class="row">
      <strong class="mono">{point}</strong>
      <button type="button" aria-label="{STRINGS.remove} {point}" onclick={() => delete settings.draft.measurements[point]}>
        {STRINGS.remove}
      </button>
    </div>
    {#each VALUES as [key, label] (key)}
      <div class="row">
        <span class="lbl">{label}</span>
        <Field table="TomlMeasurementSettings" {key} label="{label} {point}" path={["measurements", point, key]}
          errorPath={P.measurement(point, key)} state={ABSENT[key]} />
      </div>
    {/each}
    <Errors path="measurements.{point}" />
  </div>
{:else}
  <p class="muted small">{STRINGS.none}</p>
{/each}
<form class="row" onsubmit={add}>
  <input type="text" aria-label={STRINGS.name} placeholder={STRINGS.name} bind:value={name} />
  <button type="submit">{STRINGS.add}</button>
  {#if error}<div class="field-err" role="alert">{error}</div>{/if}
</form>

