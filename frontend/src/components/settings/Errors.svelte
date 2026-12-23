<script lang="ts">
  import { settings } from "../../settings/store.svelte";

  let { path }: { path: string } = $props();
</script>

{#each settings.errorsAt(path) as error, i (i)}
  <div class="field-err">{error.message}</div>
{/each}
