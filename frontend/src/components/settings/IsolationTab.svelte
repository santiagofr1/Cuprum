<script lang="ts">
  // What the creepage and clearance check needs: the data of the board and the equipment, and the isolation barriers.
  import { P, type State } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import Field from "./Field.svelte";
  import NetListField from "./NetListField.svelte";

  const STRINGS = {
    shared: "Board and equipment",
    sharedNote: "For creepage and clearance by IEC 60664-1. The check says what is missing; nothing is assumed.",
    fields: {
      pollution_degree: "Pollution degree",
      material_group: "Material group (by CTI)",
      altitude_m: "Highest altitude (m)",
      overvoltage_category: "Overvoltage category",
      mains_v: "Mains, line to neutral (V r.m.s.)",
    },
    barriers: "Isolation barriers",
    none: "No barrier declared: there is nothing to check.",
    sides: { a: "Nets on side A", b: "Nets on side B" },
    values: {
      insulation: "Insulation",
      working_v_rms: "Working voltage (V r.m.s.)",
      working_v_peak: "Peak working voltage (V)",
      transient_v: "Impulse voltage (V)",
      off_mains: "Not connected to the mains",
    },
    kinds: { functional: "functional", basic: "basic", reinforced: "reinforced" },
    fromNets: "absent: from the net voltages",
    fromMains: "absent: from the overvoltage category and the mains",
    onMains: "absent: the temporary overvoltage of the mains applies",
    notSaid: "needed by the check",
    name: "Name of the barrier",
    add: "Add barrier",
    remove: "Remove",
    needName: "It needs a name",
    taken: (name: string) => `${name} is already declared`,
  };
  const SHARED = Object.entries(STRINGS.fields);
  const VALUES = Object.entries(STRINGS.values);
  const ABSENT: Record<string, State> = {
    insulation: { value: null, source: "missing", why: STRINGS.notSaid },
    working_v_rms: { value: null, source: "default", why: STRINGS.fromNets, keep: true },
    working_v_peak: { value: null, source: "default", why: STRINGS.fromNets, keep: true },
    transient_v: { value: null, source: "default", why: STRINGS.fromMains, keep: true },
    off_mains: { value: null, source: "default", why: STRINGS.onMains, keep: true },
  };

  let name = $state("");
  let error = $state("");

  const barriers = $derived(Object.keys(settings.draft.barriers));
  const side = (barrier: string, key: string) => (settings.draft.barriers[barrier]?.[key] as string[] | undefined) ?? [];

  function add(e: SubmitEvent) {
    e.preventDefault();
    const wanted = name.trim();
    if (!wanted) error = STRINGS.needName;
    else if (settings.draft.barriers[wanted]) error = STRINGS.taken(wanted);
    else {
      settings.draft.barriers[wanted] = {};
      name = error = "";
    }
  }
</script>

<h3>{STRINGS.shared}</h3>
<p class="muted small">{STRINGS.sharedNote}</p>
{#each SHARED as [key, label] (key)}
  <div class="row">
    <span class="lbl">{label}</span>
    <Field table="TomlInsulationSettings" {key} {label} path={["insulation", key]} errorPath={P.insulation(key)} optional
      state={{ value: null, source: "missing", why: STRINGS.notSaid }} />
  </div>
{/each}

<h3>{STRINGS.barriers}</h3>
{#each barriers as barrier (barrier)}
  <div class="panel-box" data-barrier={barrier}>
    <div class="row">
      <strong class="mono">{barrier}</strong>
      <button type="button" aria-label="{STRINGS.remove} {barrier}" onclick={() => delete settings.draft.barriers[barrier]}>
        {STRINGS.remove}
      </button>
    </div>
    {#each ["a", "b"] as const as key (key)}
      <span class="muted small">{STRINGS.sides[key]}</span>
      <NetListField path={["barriers", barrier, key]} errorPath={P.barrier(barrier, key)}
        label="{STRINGS.sides[key]} {barrier}" taken={side(barrier, key === "a" ? "b" : "a")} />
    {/each}
    {#each VALUES as [key, label] (key)}
      <div class="row">
        <span class="lbl">{label}</span>
        <Field table="TomlBarrierSettings" {key} label="{label} {barrier}" path={["barriers", barrier, key]} optional
          state={ABSENT[key]} choices={STRINGS.kinds} errorPath={P.barrier(barrier, key)} />
      </div>
    {/each}
  </div>
{:else}
  <p class="muted small">{STRINGS.none}</p>
{/each}
<form class="row" onsubmit={add}>
  <input type="text" id="barrier-name" autocomplete="off" aria-label={STRINGS.name} placeholder={STRINGS.name} bind:value={name} />
  <button type="submit" id="barrier-add">{STRINGS.add}</button>
  {#if error}<div class="field-err" role="alert">{error}</div>{/if}
</form>
