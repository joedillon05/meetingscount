// Turns the screens in html/ into PNGs, plain and in a device frame.
// Needs Node and Playwright: npm i -D playwright && npx playwright install chromium
// Run from this folder: node capture.mjs
import { chromium } from 'playwright';
import fs from 'fs';
import path from 'path';
import { fileURLToPath, pathToFileURL } from 'url';

const here = path.dirname(fileURLToPath(import.meta.url));
const screens = JSON.parse(fs.readFileSync(path.join(here, 'html/screens.json'), 'utf8'));
const size = { phone: { width: 390, height: 844 }, desktop: { width: 1280, height: 800 } };
fs.mkdirSync(path.join(here, 'png/plain'), { recursive: true });
fs.mkdirSync(path.join(here, 'png/framed'), { recursive: true });

const browser = await chromium.launch();
for (const { file, kind } of screens) {
  const plain = await browser.newPage({ viewport: size[kind], deviceScaleFactor: 2 });
  await plain.goto(pathToFileURL(path.join(here, `html/${file}.html`)).href);
  await plain.evaluate(() => document.fonts.ready);
  await plain.screenshot({ path: path.join(here, `png/plain/${file}.png`) });
  await plain.close();

  const framed = await browser.newPage({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2 });
  await framed.goto(pathToFileURL(path.join(here, 'frame.html')).href + `?screen=${file}&kind=${kind}`);
  await framed.waitForTimeout(500);
  await framed.locator('#shot').screenshot({ path: path.join(here, `png/framed/${file}.png`) });
  await framed.close();
  console.log('captured', file);
}
await browser.close();
