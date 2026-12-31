import { chromium } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import assert from "node:assert/strict";

const output = process.argv[2];
if (!output || !process.env.PREVIEW_PASSWORD) throw new Error("Provide an output directory and PREVIEW_PASSWORD.");
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto("http://127.0.0.1:5210/login");
  await page.getByLabel(/email or username/i).fill("demo.inventory");
  await page.getByLabel(/^password$/i).fill(process.env.PREVIEW_PASSWORD);
  await page.getByRole("button", { name: /login|sign in/i }).click();
  await page.waitForURL("**/portal/**", { timeout: 30000 });
  for (const [name, width, height] of [["desktop",1440,900],["tablet",900,1100],["mobile",390,844]]) {
    await page.setViewportSize({width,height});
    await page.goto("http://127.0.0.1:5210/portal/supply-chain?tab=Overview");
    await page.getByText("Stock movement trend", {exact:true}).waitFor();
    for (const theme of ["light","dark"]) {
      if (theme === "dark") await page.getByRole("button",{name:"Dark mode"}).click();
      await page.waitForTimeout(700);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, name + " overflow");
      await page.screenshot({path:output + "/" + name + "-" + theme + ".png", fullPage:true});
      if (name === "desktop") await page.screenshot({path:output + "/desktop-" + theme + "-viewport.png"});
    }
    if (await page.getByRole("button",{name:"Light mode"}).count()) await page.getByRole("button",{name:"Light mode"}).click();
    console.log(name + " screenshots captured without horizontal overflow");
  }
  await page.setViewportSize({width:1440,height:900});
  await page.getByLabel("Store",{exact:true}).selectOption({label:"CENTRAL-01 — Central Medical Store (Demo)"});
  await page.getByLabel("Category",{exact:true}).selectOption({label:"SYN-INV — Synthetic supplies"});
  await page.getByRole("button",{name:"Apply",exact:true}).click();
  await page.getByText(/Applied scope/).waitFor();
  await page.getByText("Stock movement trend",{exact:true}).waitFor();
  await page.getByRole("button",{name:/Low-stock items.*View reorder alerts/}).click();
  await page.getByRole("button",{name:"Close details"}).waitFor();
  await page.screenshot({path:output + "/desktop-drilldown.png",fullPage:true});
  for (const [language, heading, direction] of [
    ["1","ఇన్వెంటరీ స్థితి","ltr"], ["2","इन्वेंटरी की स्थिति","ltr"], ["3","انوینٹری کا جائزہ","rtl"], ["0","Inventory at a glance","ltr"]
  ]) {
    await page.getByLabel("Dashboard language").selectOption(language);
    await page.getByRole("heading",{name:heading,exact:true}).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.dir), direction);
    if (direction === "rtl") {
      await page.setViewportSize({width:390,height:844});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      await page.screenshot({path:output + "/mobile-urdu-rtl.png",fullPage:true});
    }
  }
  await page.getByLabel("Store",{exact:true}).focus();
  assert.equal(await page.getByLabel("Store",{exact:true}).evaluate(el => el.matches(":focus")), true);
  console.log("Regional headings, RTL layout and keyboard focus verified");
  await context.close();
} finally { await browser.close(); }
