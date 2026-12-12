import type { Locator, Page, TestInfo } from "@playwright/test";

import { expect, test } from "./fixtures";

type ViewportSpec = {
  name: "1440" | "1280" | "1024" | "768" | "390" | "360";
  width: number;
  height: number;
  isPhone: boolean;
};

const VIEWPORTS: ViewportSpec[] = [
  { name: "1440", width: 1440, height: 900, isPhone: false },
  { name: "1280", width: 1280, height: 800, isPhone: false },
  { name: "1024", width: 1024, height: 768, isPhone: false },
  { name: "768", width: 768, height: 1024, isPhone: false },
  { name: "390", width: 390, height: 844, isPhone: true },
  { name: "360", width: 360, height: 780, isPhone: true },
];

type LcpResult = {
  startTime: number;
  element: string;
  size: number;
  url: string;
};

declare global {
  interface Window {
    __gwizLcp?: LcpResult;
  }
}

async function installLcpObserver(page: Page): Promise<void> {
  await page.addInitScript(() => {
    window.__gwizLcp = { startTime: 0, element: "", size: 0, url: "" };
    if (typeof PerformanceObserver === "undefined") {
      return;
    }
    try {
      const observer = new PerformanceObserver((list) => {
        const entries = list.getEntries() as Array<
          PerformanceEntry & { element?: Element | null; size?: number; url?: string }
        >;
        const last = entries[entries.length - 1];
        if (!last) {
          return;
        }
        window.__gwizLcp = {
          startTime: last.startTime,
          element: last.element ? last.element.tagName.toLowerCase() : "",
          size: last.size ?? 0,
          url: last.url ?? "",
        };
      });
      observer.observe({ type: "largest-contentful-paint", buffered: true });
    } catch {
      // Ignore if unsupported.
    }
  });
}

async function waitForHeroAndFonts(page: Page): Promise<void> {
  await page.evaluate(async () => {
    await document.fonts.ready;
    const heroImg = document.querySelector<HTMLImageElement>('img[fetchpriority="high"]');
    if (heroImg && !heroImg.complete) {
      await new Promise<void>((resolve) => {
        heroImg.addEventListener("load", () => resolve(), { once: true });
        heroImg.addEventListener("error", () => resolve(), { once: true });
      });
    }
    await new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
  });
}

async function loadAllLazyImages(page: Page): Promise<void> {
  await page.evaluate(async () => {
    const maxY = document.documentElement.scrollHeight;
    for (let y = 0; y <= maxY; y += 600) {
      window.scrollTo({ top: y, behavior: "instant" });
      await new Promise((resolve) => setTimeout(resolve, 40));
    }
    window.scrollTo({ top: maxY, behavior: "instant" });
    await Promise.all(
      Array.from(document.images).map((img) => {
        if (img.complete) {
          return Promise.resolve();
        }
        return new Promise<void>((resolve) => {
          img.addEventListener("load", () => resolve(), { once: true });
          img.addEventListener("error", () => resolve(), { once: true });
        });
      }),
    );
    window.scrollTo({ top: 0, behavior: "instant" });
    await new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
  });
}

async function computeContrast(locator: Locator): Promise<number> {
  return locator.evaluate((el) => {
    const parseColor = (raw: string): [number, number, number, number] => {
      const match = raw.match(/rgba?\(([^)]+)\)/);
      if (!match) {
        return [0, 0, 0, 1];
      }
      const parts = match[1].split(",").map((part) => Number.parseFloat(part.trim()));
      return [parts[0] ?? 0, parts[1] ?? 0, parts[2] ?? 0, parts[3] ?? 1];
    };
    const blend = (
      top: [number, number, number, number],
      bottom: [number, number, number],
    ): [number, number, number] => {
      const a = top[3];
      return [
        a * top[0] + (1 - a) * bottom[0],
        a * top[1] + (1 - a) * bottom[1],
        a * top[2] + (1 - a) * bottom[2],
      ];
    };
    const getEffectiveBg = (node: Element | null): [number, number, number] => {
      const stack: Array<[number, number, number, number]> = [];
      let cur: Element | null = node;
      while (cur) {
        const bg = parseColor(getComputedStyle(cur).backgroundColor);
        if (bg[3] > 0) {
          stack.unshift(bg);
          if (bg[3] >= 0.999) {
            break;
          }
        }
        cur = cur.parentElement;
      }
      let result: [number, number, number] = [16, 16, 18];
      for (const layer of stack) {
        result = blend(layer, result);
      }
      return result;
    };
    const srgb = (c: number) => {
      const v = c / 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    };
    const luminance = ([r, g, b]: [number, number, number]) =>
      0.2126 * srgb(r) + 0.7152 * srgb(g) + 0.0722 * srgb(b);

    const style = getComputedStyle(el);
    const fg = parseColor(style.color);
    const bg = getEffectiveBg(el);
    const l1 = luminance([fg[0], fg[1], fg[2]]);
    const l2 = luminance(bg);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  });
}

async function saveShot(page: Page, info: TestInfo, name: string, fullPage: boolean): Promise<void> {
  await page.screenshot({
    animations: "disabled",
    fullPage,
    path: info.outputPath(`ui-landing-${name}.png`),
  });
}

for (const vp of VIEWPORTS) {
  test(`landing gallery ${vp.name}`, async ({ page }, info) => {
    test.skip(vp.isPhone !== (info.project.name === "mobile-360"));
    test.setTimeout(60_000);

    const externalFontRequests: string[] = [];
    page.on("request", (req) => {
      const url = req.url();
      if (url.includes("fonts.googleapis.com") || url.includes("fonts.gstatic.com")) {
        externalFontRequests.push(url);
      }
    });

    await installLcpObserver(page);
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await page.goto("/", { waitUntil: "load" });
    await waitForHeroAndFonts(page);

    if (vp.name === "1440" || vp.name === "390") {
      await saveShot(page, info, `${vp.name}-hero`, false);
      await expect.poll(() => page.evaluate(() => window.__gwizLcp?.startTime ?? 0)).toBeGreaterThan(0);
      const lcp = await page.evaluate(() => window.__gwizLcp ?? { startTime: 0, element: "", size: 0, url: "" });
      console.log(`[LCP] ${vp.name}: ${Math.round(lcp.startTime)}ms (${lcp.element} ${lcp.size}px)`);
      expect(lcp.startTime).toBeLessThan(2500);
    }

    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    expect(externalFontRequests).toEqual([]);

    const heroShot = page.locator('img[fetchpriority="high"]');
    await expect(heroShot).toHaveCount(1);

    await loadAllLazyImages(page);

    const imgIntegrity = await page.evaluate(() => {
      const imgs = Array.from(document.images);
      return imgs.map((img) => ({
        src: img.getAttribute("src") ?? "",
        widthAttr: img.getAttribute("width"),
        heightAttr: img.getAttribute("height"),
        loading: img.getAttribute("loading"),
        fetchPriority: img.getAttribute("fetchpriority"),
        complete: img.complete,
        naturalWidth: img.naturalWidth,
      }));
    });
    for (const img of imgIntegrity) {
      expect(img.widthAttr).toBeTruthy();
      expect(img.heightAttr).toBeTruthy();
      expect(img.complete).toBe(true);
      expect(img.naturalWidth).toBeGreaterThan(0);
      if (!img.fetchPriority && !img.src.includes("spark-hero")) {
        expect(img.loading).toBe("lazy");
      }
    }

    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(vp.width);
    await saveShot(page, info, `${vp.name}-full`, true);
  });
}

test("landing interactions, contrast, reduced motion, and off-screen pause", async ({ page }, info) => {
  test.setTimeout(60_000);
  const isPhoneProject = info.project.name === "mobile-360";
  const width = isPhoneProject ? 390 : 1440;
  const height = isPhoneProject ? 844 : 900;

  await page.setViewportSize({ width, height });
  await page.goto("/", { waitUntil: "load" });
  await waitForHeroAndFonts(page);

  // Contrast checks on key dark & orange-band surfaces
  expect(await computeContrast(page.locator(".lp-hero-body"))).toBeGreaterThanOrEqual(4.5);
  expect(await computeContrast(page.locator(".lp-hero-cta"))).toBeGreaterThanOrEqual(4.5);
  expect(await computeContrast(page.locator(".lp-privacy-title"))).toBeGreaterThanOrEqual(4.5);
  expect(await computeContrast(page.locator(".lp-privacy-card-body").first())).toBeGreaterThanOrEqual(4.5);
  expect(await computeContrast(page.locator(".lp-privacy-cta"))).toBeGreaterThanOrEqual(4.5);

  // IntersectionObserver pauses hero animations when scrolled off-screen
  const heroTilt = page.locator(".lp-hero .lp-tilt");
  await expect.poll(() => heroTilt.evaluate((el) => getComputedStyle(el).animationPlayState)).toBe("running");
  await page.locator("#faq").scrollIntoViewIfNeeded();
  await expect.poll(() => heroTilt.evaluate((el) => getComputedStyle(el).animationPlayState)).toBe("paused");
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  await expect.poll(() => heroTilt.evaluate((el) => getComputedStyle(el).animationPlayState)).toBe("running");

  // Carousel: no "scroll to explore" copy, arrow keys, and mouse drag
  await expect(page.getByText(/scroll to explore/i)).toHaveCount(0);
  const carousel = page.getByRole("region", { name: "Workspace apps" });
  await carousel.scrollIntoViewIfNeeded();
  expect(await carousel.evaluate((el) => el.scrollLeft)).toBe(0);

  await carousel.focus();
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => carousel.evaluate((el) => el.scrollLeft)).toBeGreaterThan(100);

  await page.keyboard.press("ArrowLeft");
  await expect.poll(() => carousel.evaluate((el) => el.scrollLeft)).toBe(0);

  if (!isPhoneProject) {
    const box = await carousel.boundingBox();
    expect(box).not.toBeNull();
    const startX = box!.x + box!.width * 0.75;
    const y = box!.y + box!.height * 0.5;
    await page.mouse.move(startX, y);
    await page.mouse.down();
    await expect(carousel).toHaveClass(/is-dragging/);
    await expect.poll(() => carousel.evaluate((el) => getComputedStyle(el).cursor)).toBe("grabbing");
    await page.mouse.move(startX - 450, y, { steps: 10 });
    await expect.poll(() => carousel.evaluate((el) => el.scrollLeft)).toBeGreaterThan(300);
    await page.mouse.up();
    await expect(carousel).not.toHaveClass(/is-dragging/);
    await expect.poll(() => carousel.evaluate((el) => el.scrollLeft)).toBeGreaterThan(300);
  }

  // FAQ toggle
  const firstDetails = page.locator(".lp-faq-item").nth(0);
  const secondDetails = page.locator(".lp-faq-item").nth(1);
  await expect(firstDetails).toHaveAttribute("open", "");
  await expect(secondDetails).not.toHaveAttribute("open", "");
  await firstDetails.locator("summary").click();
  await expect(firstDetails).not.toHaveAttribute("open", "");
  await secondDetails.locator("summary").click();
  await expect(secondDetails).toHaveAttribute("open", "");

  // All sign-in buttons start /auth/google/login
  await page.route("**/auth/google/login*", (route) =>
    route.request().method() === "GET"
      ? route.fulfill({ status: 200, contentType: "text/plain", body: "login intercepted" })
      : route.continue(),
  );
  const count = await page.locator("button.lp-bp").count();
  expect(count).toBe(3);
  for (let i = 0; i < count; i += 1) {
    if (i > 0) {
      await page.goto("/", { waitUntil: "load" });
    }
    const btn = page.locator("button.lp-bp").nth(i);
    await expect(btn).toBeEnabled();
    const loginRequest = page.waitForRequest(
      (req) => req.method() === "GET" && new URL(req.url()).pathname === "/auth/google/login",
    );
    await btn.click();
    await loginRequest;
  }

  // ?account_deleted=1 notice remains visible and dismissible
  await page.goto("/?account_deleted=1", { waitUntil: "load" });
  const deletedNotice = page.getByText("Your GWiz account and data were deleted. You are signed out.");
  await expect(deletedNotice).toBeVisible();
  await page.getByRole("button", { name: "Dismiss" }).click();
  await expect(deletedNotice).toHaveCount(0);

  // Reduced motion freezes animations and transitions
  if (!isPhoneProject) {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/", { waitUntil: "load" });
    await waitForHeroAndFonts(page);
    await loadAllLazyImages(page);

    expect(await page.locator(".lp-hero .lp-tilt").evaluate((el) => getComputedStyle(el).animationName)).toBe("none");
    expect(await page.locator(".lp-hero .lp-glow").evaluate((el) => getComputedStyle(el).animationName)).toBe("none");
    expect(await page.locator(".lp-hero-cta").evaluate((el) => getComputedStyle(el).transitionDuration)).toBe("0s");
    await saveShot(page, info, "1440-reduced-motion", true);
  }
});
