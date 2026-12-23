// Plays the built site and saves what it looks like, for the README clip and the link preview.
//
//   PLAYWRIGHT=<path to a playwright package> node tools/record-clip.mjs <empty folder for the frames>
//   ../.venv/Scripts/python.exe -I -X utf8 ../scripts/make_clip.py <that folder>      (needs Pillow)
//
// Without a folder it saves only the link preview. Build again afterwards to put that in the site.
//
// The pointer is drawn by this script. Everything else is the site as a visitor sees it, at normal speed.
import { mkdirSync, readdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { serve } from "./serve.mjs";

if (!process.env.PLAYWRIGHT) throw new Error("usage: PLAYWRIGHT=<package> node tools/record-clip.mjs [frames folder]");
const folder = process.argv[2] && resolve(process.argv[2]);
if (folder) {
  mkdirSync(folder, { recursive: true });
  if (readdirSync(folder).length) throw new Error(`${folder} is not empty`);
}
const { chromium } = createRequire(import.meta.url)(resolve(process.env.PLAYWRIGHT));

const site = await serve();
const browser = await chromium.launch();
const problems = [];

// The link preview: the first claim, at the size social sites ask for.
const card = await browser.newPage({ viewport: { width: 1200, height: 630 } });
await card.goto(site.base);
await card.evaluate(() => document.fonts.ready);
await card.addStyleTag({ content: ".top nav, .top .scores, .full, .about { display: none !important } body { zoom: 1.15 }" });
await card.screenshot({ path: fileURLToPath(new URL("../public/preview.png", import.meta.url)) });
await card.close();
if (!folder) {
  await browser.close();
  site.close();
  console.log("link preview saved");
  process.exit();
}

const page = await browser.newPage({ viewport: { width: 1040, height: 694 } });
page.on("pageerror", (e) => problems.push(String(e)));
await page.goto(site.base);
await page.evaluate(() => document.fonts.ready);

const frames = [];
let recording = true;
const start = performance.now();
const camera = (async () => {
  while (recording) {
    const name = `${String(frames.length).padStart(4, "0")}.png`;
    const t = Math.round(performance.now() - start);
    await page.screenshot({ path: join(folder, name) });
    frames.push({ name, t });
    await new Promise((r) => setTimeout(r, Math.max(0, 70 - (performance.now() - start - t))));
  }
})();

const rest = (ms) => page.waitForTimeout(ms);
let at = [700, 560];
async function pointer() {
  await page.evaluate(([x, y]) => {
    if (document.getElementById("pointer")) return;
    document.body.insertAdjacentHTML("beforeend", `<svg id="pointer" width="26" height="32" viewBox="0 0 26 32" style="position:fixed;left:${x}px;top:${y}px;z-index:9;pointer-events:none"><path d="M2 1.5v23l6-5.4 4.2 9.8 4.6-2-4.200-9.600h8.400z" fill="#fff" stroke="#2c0a33" stroke-width="2" stroke-linejoin="round"/></svg>`);
    addEventListener("mousemove", (e) => {
      const p = document.getElementById("pointer");
      p.style.left = `${e.clientX}px`;
      p.style.top = `${e.clientY}px`;
    });
  }, at);
}
async function glide(x, y, ms = 450) {
  const [x0, y0] = at;
  const steps = Math.max(4, Math.round(ms / 30));
  for (let i = 1; i <= steps; i++) {
    const k = i / steps;
    const e = k * k * (3 - 2 * k);
    await page.mouse.move(x0 + (x - x0) * e, y0 + (y - y0) * e);
    await rest(ms / steps / 2);
  }
  at = [x, y];
}
async function press(locator, ms) {
  const b = await locator.boundingBox();
  await glide(b.x + b.width / 2, b.y + b.height / 2, ms);
  await rest(150);
  await page.mouse.down();
  await page.mouse.up();
}
async function scrollTo(selector, gap) {
  await page.evaluate(([s, g]) => window.scrollTo({ top: document.querySelector(s).getBoundingClientRect().top + scrollY - g, behavior: "smooth" }), [selector, gap]);
  await rest(750);
}
const button = (name) => page.getByRole("button", { name, exact: true });
const link = (name) => page.getByRole("link", { name, exact: true });

await pointer();
await rest(1700);
await press(button("It was published"), 700);
await rest(2300);

await scrollTo(".replay", 16);
await press(button("3x speed"), 500);
await press(button("Play the search"), 500);
await rest(5200);

await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
await rest(600);
await press(link("The odds"), 500);
await page.locator(".odds").waitFor();
await scrollTo(".odds .lead-in", 20);
await rest(1100);
const slider = await page.locator("#found").boundingBox();
const x = (share) => slider.x + 14 + share * (slider.width - 28);
await glide(x(14 / 15), slider.y + slider.height / 2, 500);
await page.mouse.down();
await glide(x(0.4), at[1], 1700);
await page.mouse.up();
await rest(1100);

await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
await rest(600);
await press(link("The catalog"), 500);
await page.locator(".wells-catalog").waitFor();
await scrollTo(".bench-catalog", 16);
await press(page.locator('[data-n="54"]'), 500);
await rest(1100);
await press(page.locator('[data-n="207"]'), 500);
await rest(1900);

recording = false;
await camera;
writeFileSync(join(folder, "frames.json"), JSON.stringify({ frames, end: Math.round(performance.now() - start) }));
await browser.close();
site.close();
if (problems.length) throw new Error(problems.join("\n"));
console.log(`${frames.length} frames in ${((performance.now() - start) / 1000).toFixed(1)} s`);
