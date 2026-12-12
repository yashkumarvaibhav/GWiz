import type { Locator } from "@playwright/test";
import { USER_STATE, expect, test } from "./fixtures";

test.use({ storageState: USER_STATE, reducedMotion: "reduce" });

async function checkLayout(dialog: Locator, phone: boolean) {
  const issues = await dialog.evaluate((root, mobile) => {
    const errors: string[] = [];
    // Composite translucent card and chip backgrounds over the dialog before measuring text.
    const canvas = document.createElement("canvas").getContext("2d")!;
    function luminance() {
      const [r, g, b] = Array.from(canvas.getImageData(0, 0, 1, 1).data, (channel) => {
        const v = channel / 255;
        return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    }
    function paint(color: string) {
      canvas.fillStyle = color;
      canvas.fillRect(0, 0, 1, 1);
    }
    for (const el of [root, ...root.querySelectorAll<HTMLElement>("*")]) {
      const { width, height } = el.getBoundingClientRect();
      if (!width || !height || el.matches("option, svg, svg *")) continue;
      const style = getComputedStyle(el);
      if (!el.matches("input, select") && el.scrollWidth > el.clientWidth + 1) {
        errors.push("Overflow: " + el.outerHTML.slice(0, 90));
      }
      if (mobile && el.matches("button, a, select, input")) {
        const target = el.matches("[type=checkbox]") ? el.closest("label")! : el;
        const rect = target.getBoundingClientRect();
        if (rect.width < 44 || rect.height < 44) errors.push("Small target: " + el.outerHTML);
        if (el.matches("input[type=text], select") && parseFloat(style.fontSize) < 16) errors.push("Small input");
      }
      const placeholder = el.matches("input:placeholder-shown");
      if (!el.matches("input[type=text], select") &&
          !Array.from(el.childNodes).some(node => node.nodeType === Node.TEXT_NODE && node.textContent?.trim())) continue;
      const layers = [];
      for (let parent: Element | null = el; parent; parent = parent.parentElement) {
        layers.push(getComputedStyle(parent).backgroundColor);
        if (parent === root) break;
      }
      layers.reverse().forEach(paint);
      const bg = luminance();
      paint(placeholder ? getComputedStyle(el, "::placeholder").color : style.color);
      const fg = luminance();
      const ratio = (Math.max(bg, fg) + 0.05) / (Math.min(bg, fg) + 0.05);
      if (ratio < 4.5) errors.push(`Contrast ${ratio}: ${el.outerHTML.slice(0, 90)}`);
    }
    return errors;
  }, phone);
  expect(issues).toEqual([]);
}

for (const theme of ["dark", "light"]) {
  test(`Settings presentation in ${theme}`, async ({ page }, info) => {
    const { width, height } = page.viewportSize()!;
    const phone = width === 360;
    await page.addInitScript(mode => localStorage.setItem("gwiz.theme", mode), theme);
    // The phone header replaces the account button in a populated chat.
    const timestamp = "2026-01-01T12:00:00Z";
    const session = { id: "settings-home", title: "New conversation", created_at: timestamp, updated_at: timestamp };
    await page.route("**/sessions**", route => {
      const request = route.request();
      if (new URL(request.url()).pathname === "/sessions") {
        return route.fulfill({ json: request.method() === "GET" ? [session] : session });
      }
      return route.fulfill({ json: { session, messages: [], tool_calls: [], pending_confirmation: null } });
    });
    const prefs = {
      preferred_meeting_duration_minutes: 30,
      preferred_hour_start: 9,
      preferred_hour_end: 18,
      default_timezone: "Asia/Kolkata",
      response_style: "balanced",
    };
    let saved: unknown;
    await page.route("**/preferences", route => {
      if (route.request().method() === "PUT") saved = route.request().postDataJSON();
      return route.fulfill({ json: saved ?? prefs });
    });
    const facts = new Map([
      ["Signature", { value: "Best, Alex", pinned: true }],
      ["Course", { value: "Operating Systems", pinned: false }],
      ["Project".repeat(12), { value: "scheduling".repeat(25), pinned: false }],
    ]);
    await page.route("**/memory", route => route.fulfill({ json: {
      entries: Array.from(facts, ([key, fact]) => ({
        key, ...fact, source: "user", updated_at: "2026-01-01T12:00:00Z",
      })),
      total: facts.size, cap: 50,
    } }));
    await page.route("**/memory/*", route => {
      const request = route.request();
      const key = decodeURIComponent(new URL(request.url()).pathname.slice("/memory/".length));
      if (request.method() === "DELETE") {
        facts.delete(key);
        return route.fulfill({ status: 204 });
      }
      facts.set(key, request.postDataJSON());
      return route.fulfill({ json: { key, ...facts.get(key) } });
    });

    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await page.getByRole("button", { name: /Account menu|Account and settings/ }).click();
    await page.getByRole("menuitem", { name: "Settings" }).click();
    const dialog = page.getByRole("dialog", { name: "Settings" });
    const capture = async (tab: string) => {
      await page.mouse.move(0, 0);
      await page.evaluate(() => document.fonts.ready.then(() => true));
      await checkLayout(dialog, phone);
      await page.screenshot({ path: info.outputPath(`settings-${width}-${theme}-${tab}.png`) });
    };
    const save = dialog.getByRole("button", { name: "Save", exact: true });
    await expect(save).toBeInViewport({ ratio: 1 });
    const box = (await dialog.boundingBox())!;
    expect(box.width).toBe(phone ? width : 680);
    if (phone) expect(box.height).toBe(height);
    const bar = (await save.boundingBox())!;
    expect(bar.y + bar.height).toBeCloseTo(box.y + box.height - (phone ? 28 : 25), 0);
    if (phone) expect(bar.width).toBe(width - 32);
    await dialog.getByRole("button", { name: "Close settings" }).focus();
    await page.keyboard.press("Tab");
    const active = dialog.getByRole("tab", { selected: true });
    await expect(active).toBeFocused();
    await expect(active).toHaveCSS("outline-style", "solid");
    await expect(active).toHaveCSS("outline-width", "2px");
    await capture("preferences");
    await dialog.getByRole("button", { name: /Detailed/ }).click();
    await dialog.getByLabel("Time zone").fill("America/Argentina/Buenos_Aires");
    await save.click();
    await expect(dialog.getByRole("status")).toHaveText("Saved");
    expect(saved).toEqual({ ...prefs, response_style: "detailed", default_timezone: "America/Argentina/Buenos_Aires" });

    await dialog.getByRole("tab", { name: "Memory" }).click();
    await expect(dialog.getByText("3 of 50 used")).toBeVisible();
    await capture("memory");
    await dialog.getByLabel("memory key").fill("Team");
    await dialog.getByLabel("memory value").fill("Design");
    await dialog.getByRole("checkbox").check();
    await dialog.getByRole("button", { name: "Add", exact: true }).click();
    await dialog.getByRole("button", { name: "Unpin Team" }).click();
    await expect(dialog.getByRole("button", { name: "Pin Team", exact: true })).toBeEnabled();
    page.once("dialog", prompt => prompt.accept());
    await dialog.getByRole("button", { name: "Forget Team" }).click();
    await expect(dialog.getByText("3 of 50 used")).toBeVisible();
    expect(facts.has("Team")).toBe(false);

    await dialog.getByRole("tab", { name: "Account" }).click();
    await dialog.getByRole("button", { name: "Delete my account and data" }).click();
    await capture("account");
    await dialog.getByLabel("Type DELETE to confirm").fill("delete");
    await expect(dialog.getByRole("button", { name: "Permanently delete account" })).toBeDisabled();
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
  });
}
