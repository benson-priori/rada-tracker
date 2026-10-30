import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(import.meta.url);
const source = path.join(
  path.dirname(require.resolve("maplibre-gl/package.json")),
  "dist/maplibre-gl-worker.mjs",
);
const target = path.join(process.cwd(), "public/maplibre-gl-worker.mjs");
fs.mkdirSync(path.dirname(target), { recursive: true });
fs.copyFileSync(source, target);
