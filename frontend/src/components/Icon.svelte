<script lang="ts">
  const PATHS = {
    open: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
    reload: "M20 11a8 8 0 1 0-2.3 6.3M20 4v7h-7",
    bug: "M12 9v5m0 3v.01M10.3 4.3 2.6 18a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0z",
    fit: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
    layers: "m12 3 9 5-9 5-9-5zM3 13l9 5 9-5",
    up: "M12 19V5M6 11l6-6 6 6",
    folder: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
    project: "M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM14 3v5h5",
    close: "M6 6l12 12M18 6 6 18",
  } as const;

  let { name }: { name: keyof typeof PATHS } = $props();
</script>

<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d={PATHS[name]} /></svg>
