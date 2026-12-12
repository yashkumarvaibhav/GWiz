const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function capture(browser, path, width, theme) {
  const page = await browser.newPage({ viewport: { width, height: 820 }, colorScheme: "light" });
  await page.addInitScript(value => {
    if (value && !localStorage.getItem("gwiz.theme")) localStorage.setItem("gwiz.theme", value);
  }, theme === "light" ? theme : null);
  await page.goto("http://127.0.0.1:8765/" + path);
  const fonts = await page.evaluate(async () => {
    await document.fonts.ready;
    return [...document.fonts].filter(face => face.status === "loaded").map(face => face.family);
  });
  assert.match(fonts.join(), /Bricolage Grotesque/);
  assert.match(fonts.join(), /DM Sans/);
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), theme);
  const toc = page.locator(".contents details");
  assert.equal(await toc.evaluate(el => el.open), width > 720);
  assert.deepEqual(await toc.locator("a").allTextContents(), await page.locator("h2").allTextContents());
  const checkWidth = async () => assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
  await checkWidth();
  await page.screenshot({ path: `legal-gallery/${path}-${width}-${theme}.png`, fullPage: true });
  if (width <= 720) await toc.locator("summary").click();
  await checkWidth();
  if (path === "privacy") {
    await page.locator("article summary").click();
    await checkWidth();
  }
  await toc.locator("a").nth(1).click();
  await page.waitForSelector('.contents a:nth-of-type(2)[aria-current="location"]', { timeout: 3000 });
  await page.evaluate(() => localStorage.setItem("gwiz.theme", "system"));
  await page.reload();
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "light");
  await page.emulateMedia({ colorScheme: "dark" });
  await page.waitForSelector('html[data-theme="dark"]');
  await page.close();
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const path of ["privacy", "terms"])
      for (const width of [1280, 360])
        for (const theme of ["dark", "light"]) await capture(browser, path, width, theme);
  } finally {
    await browser.close();
  }
})();
