<script lang="ts">
  import type { Snippet } from "svelte";
  import type { ProjectId } from "../api/client";
  import Icon from "./Icon.svelte";

  const STRINGS = {
    brand: "Cuprum",
    open: "Open project",
    reload: "Reload",
    bug: "Report a bug",
    classic: "Classic interface",
  };

  let { version, commit, project, status, canReload, onopen, onreload, onbug, run }: {
    version: string;
    commit: string | null;
    project: ProjectId | null;
    status: string;
    canReload: boolean;
    onopen: () => void;
    onreload: () => void;
    onbug: () => void;
    run?: Snippet;
  } = $props();
</script>

<header>
  <span class="brand">{STRINGS.brand}</span>
  <span id="version" class="muted mono" title={commit ? `Cuprum ${version} (${commit})` : ""}>{version ? `v${version}` : ""}</span>
  <span id="project-name" title={project?.pro ?? ""}>{project?.name ?? ""}</span>
  <span id="status" class="muted" role="status">{status}</span>
  <span class="spacer"></span>
  <button id="open-project" type="button" onclick={onopen}><Icon name="open" />{STRINGS.open}</button>
  <button id="reload" type="button" onclick={onreload} disabled={!canReload}><Icon name="reload" />{STRINGS.reload}</button>
  <button id="bug-report" type="button" onclick={onbug}><Icon name="bug" />{STRINGS.bug}</button>
  <a class="button" href="/">{STRINGS.classic}</a>
  {@render run?.()}
</header>

<style>
  header {
    flex: none; display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 6px 16px;
    background: var(--panel); border-bottom: 1px solid var(--line);
  }
  .brand { font-weight: 600; letter-spacing: .04em; color: var(--accent); }
  #version { font-size: 11px; margin-left: -6px; }
  #project-name { font-weight: 600; }
  #status { font-size: 12px; min-width: 0; overflow-wrap: anywhere; }
  .spacer { flex: 1; }
</style>
