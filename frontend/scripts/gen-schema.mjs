// The limits, choices and help texts of cuprum.toml, taken from the Toml* schemas of openapi.json for the settings forms.
import { readFileSync, writeFileSync } from "node:fs";

const KEEP = ["description", "minimum", "maximum", "exclusiveMinimum", "enum", "type"];
const here = (path) => new URL(path, import.meta.url);
const { schemas } = JSON.parse(readFileSync(here("../openapi.json"), "utf8")).components;

const pick = (node) => Object.fromEntries(KEEP.filter((k) => k in node).map((k) => [k, node[k]]));

const out = {};
for (const name of Object.keys(schemas).filter((n) => n.startsWith("Toml")).sort()) {
  out[name] = {};
  for (const [key, node] of Object.entries(schemas[name].properties ?? {})) {
    if (key === "proposed") continue;
    out[name][key] = pick(node);
    // a table of values (copper_um): the limits of each one
    if (typeof node.additionalProperties === "object") out[name][key].values = pick(node.additionalProperties);
  }
}
writeFileSync(here("../src/settings/schema.json"), JSON.stringify(out, null, 2) + "\n");
