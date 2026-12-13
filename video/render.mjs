// 逐格渲染 intro.html：node render.mjs <輸出資料夾> [fps] [只輸出這些秒數，逗號分隔]
// 需要 playwright-core 與已安裝的 Chromium（npx playwright install chromium）
import { chromium } from "playwright-core";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const out = path.resolve(process.argv[2] || path.join(here, "frames"));
const fps = Number(process.argv[3] || 30);
const only = process.argv[4] ? process.argv[4].split(",").map(Number) : null;
fs.mkdirSync(out, { recursive: true });

// 優先用 CHROME 環境變數，否則用 Playwright 快取裡任何一個 Chromium
function findChrome() {
  if (process.env.CHROME) return process.env.CHROME;
  const cache = path.join(process.env.HOME, "Library/Caches/ms-playwright");
  const dirs = fs.existsSync(cache) ? fs.readdirSync(cache).filter(d => /^chromium-\d+$/.test(d)).sort().reverse() : [];
  for (const d of dirs) {
    const p = path.join(cache, d, "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing");
    if (fs.existsSync(p)) return p;
  }
  return undefined;
}

const browser = await chromium.launch({ executablePath: findChrome(), args: ["--allow-file-access-from-files", "--force-color-profile=srgb"] });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
await page.goto(pathToFileURL(path.join(here, "intro.html")).href);
await page.evaluate(() => window.ready);
const duration = await page.evaluate(() => window.DURATION);

const times = only ?? Array.from({ length: Math.round(duration * fps) }, (_, i) => i / fps);
const t0 = Date.now();
for (let i = 0; i < times.length; i++) {
  await page.evaluate(t => window.render(t), times[i]);
  const name = only ? `t${String(times[i]).replace(".", "_")}.png` : `f${String(i).padStart(5, "0")}.jpg`;
  await page.screenshot({ path: path.join(out, name), type: only ? "png" : "jpeg", quality: only ? undefined : 94 });
  if (!only && i % 150 === 0) console.log(`${i}/${times.length}  ${((Date.now() - t0) / 1000).toFixed(0)}s`);
}
await browser.close();
console.log(`完成：${times.length} 格 → ${out}`);
