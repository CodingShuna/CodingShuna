// Renders snake SVGs from a precomputed contribution grid.
// Bundled locally by install.sh against Platane/snk (https://github.com/Platane/snk).
//
// Usage: node snake.mjs <cells.json> "<out.svg>?color_dots=...&color_snake=..." [...]
// cells.json: [{ "x": week, "y": weekday (0 = Sunday), "date": "YYYY-MM-DD", "count": n, "level": 0-4 }]
import * as fs from "node:fs";
import { getBestRoute } from "@snk/solver/getBestRoute";
import { getPathToPose } from "@snk/solver/getPathToPose";
import { createSvg } from "@snk/svg-creator";
import { snake4 } from "@snk/types/__fixtures__/snake";
import { cellsToGrid } from "./cellsToGrid";
import { parseEntry } from "./outputsOptions";

const [cellsFile, ...outputs] = process.argv.slice(2);
if (!cellsFile || outputs.length === 0) {
  console.error("usage: snake.mjs <cells.json> <out.svg?options> [...]");
  process.exit(1);
}

const cells = JSON.parse(fs.readFileSync(cellsFile, "utf8"));
const grid = cellsToGrid(cells);
const chain = getBestRoute(grid, snake4)!;
chain.push(...getPathToPose(chain.slice(-1)[0], snake4)!);

for (const o of outputs) {
  const out = parseEntry(o);
  if (!out || out.format !== "svg") throw new Error(`bad output: ${o}`);
  fs.writeFileSync(out.filename, createSvg(grid, cells, chain, out.drawOptions, out.animationOptions));
}
