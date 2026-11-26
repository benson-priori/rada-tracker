import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { crc32, deflateSync } from "node:zlib";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokens = readFileSync(join(root, "packages/design-tokens/src/index.ts"), "utf8");

const color = (name) => {
  const hex = tokens.match(new RegExp(`\\b${name}: "#([0-9a-f]{6})"`))?.[1];
  if (!hex) {
    throw new Error(`design token ${name} not found`);
  }

  return [0, 2, 4].map((at) => parseInt(hex.slice(at, at + 2), 16));
};

const APPS = [
  { folder: "apps/mobile/owner", mark: color("accent") },
  { folder: "apps/mobile/technicians", mark: color("green") },
];
const NIGHT = color("night");
const SIZE = 1024;
const SAMPLES = 4;

function coverage(x, y, scale) {
  const r = Math.hypot(x - 0.5, y - 0.5) / scale;
  const dot = r <= 0.11;
  const ring = r >= 0.24 && r <= 0.32;
  const arc = r >= 0.42 && r <= 0.48 && y - 0.5 < -(Math.abs(x - 0.5) * 0.6);

  return dot || ring || arc ? 1 : 0;
}

function draw(mark, scale, background) {
  const rows = [];
  for (let py = 0; py < SIZE; py += 1) {
    const row = Buffer.alloc(1 + SIZE * 4);
    for (let px = 0; px < SIZE; px += 1) {
      let hit = 0;
      for (let sy = 0; sy < SAMPLES; sy += 1) {
        for (let sx = 0; sx < SAMPLES; sx += 1) {
          hit += coverage(
            (px + (sx + 0.5) / SAMPLES) / SIZE,
            (py + (sy + 0.5) / SAMPLES) / SIZE,
            scale,
          );
        }
      }
      const alpha = hit / (SAMPLES * SAMPLES);
      const at = 1 + px * 4;
      if (background) {
        for (let c = 0; c < 3; c += 1) {
          row[at + c] = Math.round(background[c] * (1 - alpha) + mark[c] * alpha);
        }
        row[at + 3] = 255;
      } else {
        row.set([...mark, Math.round(alpha * 255)], at);
      }
    }
    rows.push(row);
  }

  return png(Buffer.concat(rows));
}

function chunk(type, data) {
  const head = Buffer.from(type, "ascii");
  const out = Buffer.alloc(12 + data.length);
  out.writeUInt32BE(data.length, 0);
  head.copy(out, 4);
  data.copy(out, 8);
  out.writeUInt32BE(crc32(Buffer.concat([head, data])), 8 + data.length);

  return out;
}

function png(raw) {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(SIZE, 0);
  header.writeUInt32BE(SIZE, 4);
  header.set([8, 6, 0, 0, 0], 8);

  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(raw, { level: 9 })),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

for (const app of APPS) {
  const assets = join(root, app.folder, "assets");
  mkdirSync(assets, { recursive: true });
  writeFileSync(join(assets, "icon.png"), draw(app.mark, 1, NIGHT));
  writeFileSync(join(assets, "adaptive-icon.png"), draw(app.mark, 0.62, null));
  writeFileSync(join(assets, "splash-icon.png"), draw(app.mark, 1, null));
}
