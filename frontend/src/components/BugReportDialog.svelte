<script lang="ts">
  import { bugReport } from "../api/client";

  const STRINGS = {
    title: "Report a bug",
    before: "Downloads a zip to attach to an",
    link: "issue",
    after: ": the logs of the last sessions, the versions of Cuprum, KiCad and the libraries, the operating system and cuprum.toml. Look through it first: names of nets, parts and files of the project can appear in it.",
    board: "Include the board snapshot",
    warning: "The snapshot holds your design: the whole board and its netlist. Include it only if you can publish it.",
    close: "Close",
    download: "Download",
    failed: "Could not make the report",
  };

  let dialog: HTMLDialogElement;
  let includeBoard = $state(false);
  let hasBoard = $state(false);
  let busy = $state(false);
  let error = $state("");

  export function show(board: boolean): void {
    includeBoard = false;
    hasBoard = board;
    error = "";
    dialog.showModal();
  }

  async function download() {
    busy = true;
    error = "";
    try {
      const { blob, filename } = await bugReport(includeBoard);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = filename;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      dialog.close();
    } catch (e) {
      error = `${STRINGS.failed}: ${(e as Error).message}`;
    } finally {
      busy = false;
    }
  }
</script>

<dialog bind:this={dialog} id="bug-dialog" aria-labelledby="bug-title">
  <h2 id="bug-title">{STRINGS.title}</h2>
  <p>{STRINGS.before}
    <a href="https://github.com/santiagofr1/Cuprum/issues" target="_blank" rel="noreferrer">{STRINGS.link}</a>{STRINGS.after}</p>
  <label><input type="checkbox" id="bug-board" bind:checked={includeBoard} disabled={!hasBoard} /> {STRINGS.board}</label>
  <p class="warning">{STRINGS.warning}</p>
  {#if error}<p class="warning" role="alert">{error}</p>{/if}
  <div class="buttons">
    <button type="button" onclick={() => dialog.close()}>{STRINGS.close}</button>
    <button id="bug-download" type="button" class="primary" onclick={download} disabled={busy}>{STRINGS.download}</button>
  </div>
</dialog>

<style>
  dialog {
    max-width: min(440px, calc(100% - 32px)); background: var(--panel-2); color: var(--text);
    border: 1px solid var(--line); border-radius: 8px; padding: 16px 20px;
  }
  dialog::backdrop { background: rgb(0 0 0 / .6); }
  h2 { font-size: 16px; margin-bottom: 8px; }
  p { margin-bottom: 8px; }
  label { display: flex; align-items: center; gap: 8px; min-height: var(--target); }
  .warning { color: var(--cmp-new); font-size: 12px; }
  .buttons { display: flex; justify-content: flex-end; gap: 8px; }
</style>
