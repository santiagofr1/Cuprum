import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

// The report: one HTML file with script, styles and fonts inside, which cuprum/report.py fills with the data of a run.
export default defineConfig({
  root: "src",
  publicDir: false,
  plugins: [svelte({ configFile: false }), viteSingleFile()],
  build: {
    outDir: "../../cuprum/web/dist",
    emptyOutDir: false, // the interface is there
    sourcemap: false,
    modulePreload: { polyfill: false },
    rolldownOptions: { input: "src/report.html" },
  },
});
