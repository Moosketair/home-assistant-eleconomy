import { chromium } from "playwright-core";
import { readFile } from "node:fs/promises";

const root = new URL("../../", import.meta.url);
const browser = await chromium.launch({executablePath:process.env.CHROMIUM || "/usr/bin/chromium",
  args:["--no-sandbox","--disable-dev-shm-usage"]});
try {
  const page = await browser.newPage();
  for (const [source, target, width, height] of [
    ["icon","icon",256,256], ["icon","icon@2x",512,512], ["eleconomy","logo",616,160], ["eleconomy","logo@2x",1232,320],
  ]) {
    const svg = await readFile(new URL(`custom_components/eleconomy/ui/${source}.svg`,root),"utf8");
    await page.setViewportSize({width,height});
    await page.setContent(`<style>body{margin:0}svg{display:block;width:100vw;height:100vh}</style>${svg}`);
    await page.screenshot({path:new URL(`docs/design/${target}.png`,root).pathname,omitBackground:true});
  }
} finally {
  await browser.close();
}
