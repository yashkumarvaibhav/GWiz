const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function checkNavigation(page, path, width) {
  const mobile = width <= 720;
  const header = page.locator("header a:visible");
  const footer = page.locator("footer a:visible");
  const headerLinks = [["gwiz", "/"], ["Privacy", "/privacy"], ["Terms", "/terms"]];
  const footerLinks = [
    ["Home", "/"],
    path === "privacy" ? ["Terms of Service", "/terms"] : ["Privacy Policy", "/privacy"],
    ["Contact", "mailto:support@trygwiz.live"],
  ];
  (mobile ? footerLinks : headerLinks).push(["Sign in", "/"]);
  for (const [links, expected] of [[header, headerLinks], [footer, footerLinks]]) {
    assert.deepEqual(await links.evaluateAll(nodes =>
      nodes.map(a => [a.textContent.trim(), a.getAttribute("href")])
    ), expected);
    if (mobile) {
      for (const link of await links.all()) {
        const box = await link.boundingBox();
        assert.ok(box.width >= 44 && box.height >= 44, await link.textContent());
        assert.ok(box.x >= 0 && box.x + box.width <= width);
      }
    }
  }
  assert.equal(await page.locator('header a[aria-current="page"]:visible').getAttribute("href"), "/" + path);
  if (mobile) {
    const [brand, privacy, terms] = await header.evaluateAll(nodes =>
      nodes.map(a => a.getBoundingClientRect().toJSON())
    );
    assert.equal(brand.left, 20);
    assert.equal(width - terms.right, 20);
    assert.equal(terms.left - privacy.right, 18);
  }
}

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
  await checkNavigation(page, path, width);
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
      for (const width of [1280, 360, 390])
        for (const theme of ["dark", "light"]) await capture(browser, path, width, theme);
  } finally {
    await browser.close();
  }
})();
