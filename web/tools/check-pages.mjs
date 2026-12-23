// Opens every built page in a real browser and checks it.
//
//   PLAYWRIGHT=<path to a playwright package> node tools/check-pages.mjs [chromium|firefox|webkit] [folder for screenshots]
//
// Fails on an accessibility problem found by axe-core (WCAG 2.2 A and AA, and its best practices), a script
// error, a failed request, a request to another server, or a page that scrolls sideways at 320, 390 or 1360 px.
// SITE=https://... checks the site at that address instead of web/out.
// axe-core finds only some kinds of problem. --plant breaks a page on purpose, and passes only if that is caught.
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { serve } from "./serve.mjs";

const require = createRequire(import.meta.url);
const plant = process.argv.includes("--plant");
const [engine = "chromium", shots] = process.argv.slice(2).filter((a) => a !== "--plant");
if (!process.env.PLAYWRIGHT) throw new Error("set PLAYWRIGHT to the folder of a playwright package");
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
if (shots) mkdirSync(shots, { recursive: true });

const site = process.env.SITE ? { base: process.env.SITE.replace(/\/$/, ""), close() {} } : await serve();
const browser = await require(resolve(process.env.PLAYWRIGHT))[engine].launch();
const page = await browser.newPage({ viewport: { width: 1360, height: 900 } });
const problems = [];
let where = "";
let missing = false; // the page for a missing address answers 404 on purpose
page.on("pageerror", (e) => problems.push(`${where}: script error: ${e}`));
page.on("console", (m) => m.type() === "error" && !missing && problems.push(`${where}: console: ${m.text()}`));
page.on("requestfailed", (r) => r.failure()?.errorText.match(/abort|cancel/i) || problems.push(`${where}: request failed: ${r.url()}`));
page.on("response", (r) => r.status() >= 400 && !missing && problems.push(`${where}: ${r.status()} ${r.url()}`));
page.on("request", (r) => r.url().startsWith(site.base) || r.url().startsWith("data:") || problems.push(`${where}: request to another server: ${r.url()}`));

let checks = 0;
async function check(name) {
  where = name;
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(900); // the colour change takes a moment
  if (shots) await page.screenshot({ path: join(shots, `${engine}-${name}.png`) });
  await page.evaluate(axe);
  const found = await page.evaluate(() =>
    window.axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] })
      .then((r) => ({ ran: r.passes.length, bad: r.violations.map((v) => `${v.id} at ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`) })));
  checks += found.ran;
  problems.push(...found.bad.map((b) => `${name}: ${b}`));
  for (const width of [320, 390, 1360]) {
    await page.setViewportSize({ width, height: 900 });
    const extra = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (extra > 0) problems.push(`${name}: ${extra} px too wide at ${width}`);
    if (shots && width === 390) await page.screenshot({ path: join(shots, `${engine}-${name}-phone.png`) });
  }
}

if (plant) {
  await page.goto(`${site.base}/odds/`);
  // React repairs whatever was changed before it took over the page
  await page.waitForFunction(() => Object.keys(document.getElementById("found")).some((k) => k.startsWith("__react")));
  await page.waitForTimeout(300);
  await page.evaluate(() => {
    document.querySelector(".odds .ask").style.color = "#d77";
    document.querySelector("label[for=found]").remove();
    document.querySelector("main").insertAdjacentHTML("beforeend", "<img src='/icon.svg'><div style='width:2000px'>wide</div>");
    setTimeout(() => { throw new Error("planted"); });
  });
  await check("planted");
  const caught = ["color-contrast", "label at", "image-alt", "script error", "too wide"].filter((k) => problems.some((p) => p.includes(k)));
  console.log(`caught ${caught.length} of 5 planted faults: ${caught.join(", ")}`);
  process.exitCode = caught.length === 5 ? 0 : 1;
} else {
  for (const p of ["odds", "catalog", "how"]) {
    where = p;
    await page.goto(`${site.base}/${p}/`);
    await check(p);
  }
  missing = true;
  await page.goto(`${site.base}/no-such-page/`);
  await check("missing");
  await page.goto("about:blank");
  missing = false;
  where = "question";
  await page.goto(site.base);
  await check("question");
  await page.getByRole("button", { name: "It was published" }).click();
  await page.locator(".replay .well").first().waitFor();
  await check("answer");
  console.log(problems.length ? problems.join("\n") : `ok: ${site.base} in ${engine} ${browser.version()}, 6 screens, ${checks} accessibility rules passed, 0 problems`);
  process.exitCode = problems.length ? 1 : 0;
}
await browser.close();
site.close();
