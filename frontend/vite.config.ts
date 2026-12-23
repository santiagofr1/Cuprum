/// <reference types="vitest/config" />
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vite";

// The build is committed in cuprum/web/dist and served by Cuprum under /static/dist/: fixed names, so a rebuild of the
// same sources gives the same files.
export default defineConfig({
  base: "/static/dist/",
  plugins: [svelte({ configFile: false })],
  build: {
    outDir: "../cuprum/web/dist",
    emptyOutDir: true,
    sourcemap: false,
    cssCodeSplit: false,
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    rolldownOptions: {
      output: {
        entryFileNames: "app.js",
        chunkFileNames: "assets/[name].js",
        assetFileNames: (asset) => (asset.names.some((n) => n.endsWith(".css")) ? "app.css" : "assets/[name][extname]"),
      },
    },
  },
  server: {
    // Cuprum accepts only its own Host and Origin; the token cookie is left by opening /?token=... through this proxy
    proxy: Object.fromEntries(
      ["/api", "^/\\?token="].map((path) => [path, {
        target: "http://127.0.0.1:8765",
        changeOrigin: true,
        headers: { origin: "http://127.0.0.1:8765" },
      }]),
    ),
  },
  test: {
    environment: "jsdom",
    include: ["tests/**/*.test.ts"],
  },
});
