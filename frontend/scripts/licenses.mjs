// The licences of the libraries and fonts that the build carries, next to it: their terms ask for it.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const BUNDLED = ["svelte", "@xyflow/svelte", "@fontsource/inter", "@fontsource/jetbrains-mono"];
const WHOLE_TREE = new Set(["@xyflow/svelte"]); // svelte's own dependencies are its compiler, which is not in the build

const seen = new Map();
function add(name, deep) {
  if (seen.has(name)) return;
  const dir = join("node_modules", name);
  if (!existsSync(dir)) return;
  const meta = JSON.parse(readFileSync(join(dir, "package.json"), "utf8"));
  if (name.startsWith("@types/")) return;
  const file = readdirSync(dir).find((f) => /^(licen[cs]e|copying)/i.test(f));
  const text = file ? readFileSync(join(dir, file), "utf8").replace(/\r\n/g, "\n").trim() : `License: ${meta.license}`;
  seen.set(name, `${name} ${meta.version}\n\n${text}`);
  if (deep) for (const dependency of Object.keys(meta.dependencies ?? {})) add(dependency, true);
}

for (const name of BUNDLED) add(name, WHOLE_TREE.has(name));
const body = [...seen.keys()].sort().map((name) => seen.get(name)).join(`\n\n${"-".repeat(72)}\n\n`);
writeFileSync("../cuprum/web/dist/THIRD-PARTY-LICENSES.txt", `${body}\n`);
