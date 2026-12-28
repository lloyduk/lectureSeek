import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import {
  SCREENSHOTS, currentTime, expectPlayingFrom, listen, locate, media, results, searchFor, seconds, upload,
} from "./helpers";

test.describe("search and play", () => {
  test("a result shows text, lecture and time, and plays from that moment", async ({ page }) => {
    const ranges: number[] = [];
    page.on("response", (r) => { if (r.url().includes("/media")) ranges.push(r.status()); });
    await page.goto("/");
    await searchFor(page, "Where does most of Iceland's electricity end up being used?");
    await expect(results(page)).toHaveCount(5);

    const first = results(page).first();
    await expect(first.locator(".lecture")).toHaveText("engineering.mp3");
    await expect(first.locator(".text")).toContainText("geothermal");
    const start = seconds(await first.locator(".time").innerText());
    await first.click();
    const at = await expectPlayingFrom(page, start);
    console.log(`  clicked ${start}s, player is at ${at.toFixed(2)}s, media responses: ${ranges}`);
    expect(ranges).toContain(206);
    await expect(first).toHaveAttribute("aria-pressed", "true");
    await page.screenshot({ path: `${SCREENSHOTS}/search.png` });

    // Another moment in the same lecture, then back to the first one.
    const other = page.locator(".results button", { hasText: "engineering.mp3" }).nth(1);
    const otherStart = seconds(await other.locator(".time").innerText());
    await other.click();
    await expect.poll(() => currentTime(page)).toBeGreaterThanOrEqual(otherStart - 0.5);
    await expectPlayingFrom(page, otherStart);
    await first.click();
    await expect.poll(async () => Math.abs((await currentTime(page)) - start)).toBeLessThan(5);

    // Another lecture replaces the player.
    await searchFor(page, "Where did the organization relocate to during WWII?");
    const history = page.locator(".results button", { hasText: "history.mp3" }).first();
    await expect(history).toBeVisible();
    await history.click();
    await expect(page.locator(".player strong")).toHaveText("history.mp3");
    await expectPlayingFrom(page, seconds(await history.locator(".time").innerText()));
    await expect(media(page)).toHaveCount(1);
  });

  for (const [lecture, question] of [
    ["engineering", "Why do lottery winners usually pick the one-time payout?"],
    ["history", "How much of the ILO's budget now comes from paid advisory work?"],
  ]) {
    test(`the sound you hear in ${lecture} is really from that moment`, async ({ page }) => {
      await page.goto("/");
      await searchFor(page, question);
      const result = page.locator(".results button", { hasText: `${lecture}.mp3` }).first();
      const start = seconds(await result.locator(".time").innerText());
      await result.click();
      await expectPlayingFrom(page, start);
      const { samples, clockAtStart } = await listen(page, 3);
      const { position, match } = locate(samples, lecture, clockAtStart);
      console.log(`  ${lecture}: result ${start}s, player clock ${clockAtStart.toFixed(2)}s, ` +
        `sound found in the original at ${position.toFixed(2)}s (match ${match.toFixed(2)})`);
      expect(match).toBeGreaterThan(0.8);
      expect(Math.abs(position - clockAtStart)).toBeLessThan(1);
    });
  }

  test("works with the keyboard alone", async ({ page }) => {
    await page.goto("/");
    await page.keyboard.press("Tab");
    await expect(page.getByLabel("What do you remember?")).toBeFocused();
    await page.keyboard.type("popcorn");
    await page.keyboard.press("Enter");
    await expect(results(page).first()).toBeVisible();
    await page.keyboard.press("Tab"); // the Search button
    await page.keyboard.press("Tab"); // the first result
    await expect(results(page).first()).toBeFocused();
    const start = seconds(await results(page).first().locator(".time").innerText());
    await page.keyboard.press("Enter");
    await expectPlayingFrom(page, start);
    await expect(results(page).first()).toBeFocused();
  });
});

test.describe("search states", () => {
  test("empty question, loading, nothing found, and errors", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Search" }).click();
    await expect(page.getByRole("alert")).toHaveText("Type something to search for.");

    let answer!: () => void;
    const held = new Promise<void>((resolve) => (answer = resolve));
    await page.route("**/api/search?*", async (route) => {
      await held;
      await route.fulfill({ json: { query: "x", results: [] } });
    });
    await searchFor(page, "underwater basket weaving");
    await expect(page.getByText("Searching…")).toBeVisible();
    answer();
    await expect(page.getByText("Nothing found for “underwater basket weaving”")).toBeVisible();

    await page.unroute("**/api/search?*");
    await page.route("**/api/search?*", (route) => route.fulfill({ status: 500, body: "Internal Server Error" }));
    await searchFor(page, "money");
    await expect(page.getByRole("alert")).toContainText("Something went wrong on the server (error 500)");

    await page.unroute("**/api/search?*");
    await page.route("**/api/search?*", (route) => route.abort());
    await searchFor(page, "money");
    await expect(page.getByRole("alert")).toContainText("Can't reach the server");
    await page.screenshot({ path: `${SCREENSHOTS}/error.png` });
  });

  test("a slow old search does not replace a newer one", async ({ page }) => {
    await page.goto("/");
    await page.route("**/api/search?q=popcorn*", async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      await route.continue().catch(() => {}); // the page has cancelled it by now
    });
    await searchFor(page, "popcorn");
    await searchFor(page, "Geneva");
    await expect(page.getByText("for “Geneva”")).toBeVisible();
    await page.waitForTimeout(2000);
    await expect(page.getByText("for “Geneva”")).toBeVisible();
  });

  test("a recording that cannot be played says so", async ({ page }) => {
    await page.goto("/");
    await page.route("**/media*", (route) => route.fulfill({ status: 404, body: "" }));
    await searchFor(page, "popcorn");
    await results(page).first().click();
    await expect(page.locator(".player")).toContainText("This recording can't be played");
  });
});

test.describe("recordings", () => {
  test("upload: live progress until ready, then found by search and playable", async ({ page }) => {
    await page.goto("/");
    // Slow the connection down, so there is an upload progress to see.
    const network = await page.context().newCDPSession(page);
    await network.send("Network.emulateNetworkConditions",
      { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: 300_000 });

    const seen: string[] = [];
    let done = false;
    const watcher = (async () => {
      while (!done) {
        const uploading = await page.locator(".upload p .muted").allInnerTexts();
        const row = await page.locator(".recordings li", { hasText: "new-lecture.mp4" }).locator(".state").allInnerTexts();
        for (const text of [...uploading, ...row]) if (seen.at(-1) !== text) seen.push(text);
        await new Promise((resolve) => setTimeout(resolve, 100));
      }
    })();
    const id = await upload(page, "new-lecture.mp4");
    const row = page.locator(".recordings li", { hasText: "new-lecture.mp4" });
    await expect(row.locator(".state")).toContainText(/Transcribing [1-9]\d*%/, { timeout: 90_000 });
    await page.screenshot({ path: `${SCREENSHOTS}/progress.png` });
    await expect(row.locator(".state")).toHaveText("Ready to search", { timeout: 90_000 });
    done = true;
    await watcher;
    console.log(`  seen on the page: ${seen.join(" | ")}`);
    expect(seen.some((text) => /^Uploading [1-9]\d?%$/.test(text))).toBe(true);
    await expect(page.getByText("new-lecture.mp4: Ready to search")).toBeAttached(); // screen readers

    // It is a video, so it must get a video player.
    const found = await (await page.request.get(`/api/search?q=organization&lecture=${id}`)).json();
    await page.route("**/api/search?*", (route) => route.fulfill({ json: found }));
    await searchFor(page, "organization");
    await results(page).last().click();
    await expect(page.locator(".player video")).toBeVisible();
    await expectPlayingFrom(page, found.results.at(-1).start_seconds);
  });

  test("a broken file ends with a clear message", async ({ page }) => {
    await page.goto("/");
    await upload(page, "broken-file.mp3");
    const row = page.locator(".recordings li", { hasText: "broken-file.mp3" });
    await expect(row).toContainText("that didn't work, trying again soon", { timeout: 60_000 });
    await expect(row).toContainText("We couldn't read any sound in this file", { timeout: 90_000 });
    await row.getByText("Technical details").click();
    await expect(row.locator("code")).toContainText("ffmpeg");
    await row.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${SCREENSHOTS}/failed.png` });
  });

  test("a file that is not a recording is refused at once", async ({ page }) => {
    await page.goto("/");
    await page.getByLabel("Upload a recording").setInputFiles(
      { name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
    await expect(page.getByRole("alert")).toHaveText('"notes.txt" is not an audio or video file.');
  });

  test("an upload can be cancelled", async ({ page }) => {
    await page.goto("/");
    const network = await page.context().newCDPSession(page);
    await network.send("Network.emulateNetworkConditions",
      { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: 50_000 });
    await page.getByLabel("Upload a recording").setInputFiles(
      { name: "cancelled.mp3", mimeType: "audio/mpeg", buffer: Buffer.alloc(3_000_000) });
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByText("Upload a recording")).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
    await expect(page.getByText("cancelled.mp3")).toHaveCount(0);
  });

  test("no recordings, and losing contact with the server", async ({ page }) => {
    await page.route("**/api/lectures", (route) => route.fulfill({ json: [] }));
    await page.goto("/");
    await expect(page.getByText("No recordings yet.")).toBeVisible();
    await page.unroute("**/api/lectures");
    await page.route("**/api/lectures", (route) => route.abort());
    await page.reload();
    await expect(page.getByRole("alert")).toContainText("Can't reach the server");
    await page.unroute("**/api/lectures"); // it comes back by itself
    await expect(page.locator(".recordings li").first()).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
  });
});

test.describe("accessibility", () => {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`no problems found by axe, ${colorScheme}`, async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      await page.goto("/");
      await expect(page.locator(".recordings li").first()).toBeVisible();
      await searchFor(page, "popcorn");
      await results(page).first().click();
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
      if (colorScheme === "dark") await page.screenshot({ path: `${SCREENSHOTS}/dark.png` });
    });
  }
});

test("phone: fits the screen, big enough to tap, and plays @phone", async ({ page }) => {
  await page.goto("/");
  await searchFor(page, "how did the unions in Sweden lose members?");
  await expect(results(page)).toHaveCount(5);
  await page.screenshot({ path: `${SCREENSHOTS}/phone-results.png` });
  const start = seconds(await results(page).first().locator(".time").innerText());
  await results(page).first().tap();
  await expectPlayingFrom(page, start);
  await page.screenshot({ path: `${SCREENSHOTS}/phone-playing.png` });
  for (const width of [412, 320]) {
    await page.setViewportSize({ width, height: 700 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  for (const target of await page.locator("button, .file-button, input[type=search]").all())
    expect((await target.boundingBox())!.height).toBeGreaterThanOrEqual(44);
});
