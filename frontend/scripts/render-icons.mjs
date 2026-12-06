// Renders public/icon.svg to the PNG sizes the manifest names, with the test browser.
// Run after changing the icon: node scripts/render-icons.mjs public
import { readFileSync } from "node:fs";
import process from "node:process";
import { chromium } from "@playwright/test";

const dir = process.argv[2];
const svg = readFileSync(`${dir}/icon.svg`, "utf8");
// Maskable: the same mark on a full square, which the device crops to its own shape.
const maskable = svg.replace('rx="96" ', "");
const browser = await chromium.launch();
const page = await browser.newPage();
for (const [name, size, source] of [
  ["pwa-192.png", 192, svg],
  ["pwa-512.png", 512, svg],
  ["maskable-512.png", 512, maskable],
  ["apple-touch-icon.png", 180, maskable],
]) {
  await page.setViewportSize({ width: size, height: size });
  await page.setContent(
    `<style>html,body{margin:0;background:transparent}svg{display:block;width:${size}px;height:${size}px}</style>${source}`,
  );
  await page.screenshot({ path: `${dir}/${name}`, omitBackground: true });
}
await browser.close();
