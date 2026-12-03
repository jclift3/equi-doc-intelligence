// Render docs/figures/html/<name>.html to docs/img/<name>.png at 2x.
// usage: node render.mjs <html_dir> <img_dir> name [name ...]
import { createRequire } from "module";
import path from "path";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const [htmlDir, imgDir, ...names] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2 });
for (const name of names) {
  await page.goto("file://" + path.resolve(htmlDir, `${name}.html`));
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(150);
  const fig = await page.$("#fig");
  await fig.screenshot({ path: path.resolve(imgDir, `${name}.png`), omitBackground: true });
  console.log("wrote", `${name}.png`);
}
await browser.close();
