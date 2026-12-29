import { appendFileSync, openSync, readSync, closeSync } from "node:fs";
import { expect, type Page } from "@playwright/test";

/** Test files made by scripts/check_m5.sh. */
export const FILES = process.env.TEST_FILES!;
export const SCREENSHOTS = "test-results/screenshots"; // the ones in docs/ were copied from here

export async function searchFor(page: Page, query: string) {
  await page.getByLabel("What do you remember?").fill(query);
  await page.getByRole("button", { name: "Search" }).click();
}

export const results = (page: Page) => page.locator(".results button");

export const media = (page: Page) => page.locator(".player audio, .player video");

export const currentTime = (page: Page) =>
  media(page).evaluate((element: HTMLMediaElement) => element.currentTime);

/** "▶ Play from 10:55" -> 655 */
export function seconds(text: string): number {
  return text.match(/[\d:]+/)![0].split(":").reduce((total, part) => total * 60 + Number(part), 0);
}

export async function expectPlayingFrom(page: Page, start: number) {
  await expect
    .poll(() => media(page).evaluate((m: HTMLMediaElement) => !m.paused && m.readyState >= 3 && !m.seeking))
    .toBe(true);
  const first = await currentTime(page);
  expect(first).toBeGreaterThanOrEqual(start - 0.5);
  expect(first).toBeLessThan(start + 8);
  await expect.poll(() => currentTime(page)).toBeGreaterThan(first); // it really runs
  return first;
}

/** Upload a file and remember the job, so check_m5.sh can delete it afterwards. */
export async function upload(page: Page, file: string) {
  const answer = page.waitForResponse(
    (r) => r.url().endsWith("/api/lectures") && r.request().method() === "POST",
  );
  await page.getByLabel("Upload a recording").setInputFiles(`${FILES}/${file}`);
  const { id } = await (await answer).json();
  appendFileSync(`${FILES}/ids`, `${id}\n`);
  return id as string;
}

const RATE = 4000; // samples per second, enough to recognise speech

/** Record what the player really plays, and the player's own clock when the recording began. */
export async function listen(page: Page, duration: number) {
  return media(page).evaluate(
    async (element: HTMLMediaElement, { rate, duration }) => {
      const context = new AudioContext({ sampleRate: rate });
      await context.resume();
      const source = context.createMediaElementSource(element);
      const recorder = context.createScriptProcessor(256, 1, 1);
      const samples: number[] = [];
      let clockAtStart = 0;
      await new Promise<void>((done) => {
        recorder.onaudioprocess = (event) => {
          const part = event.inputBuffer.getChannelData(0);
          if (samples.length === 0) {
            if (!part.some((value) => value !== 0)) return;
            clockAtStart = element.currentTime;
          }
          samples.push(...part);
          if (samples.length >= rate * duration) done();
        };
        source.connect(recorder);
        recorder.connect(context.destination);
      });
      return { samples, clockAtStart };
    },
    { rate: RATE, duration },
  );
}

/** Where in the original recording does this sound occur? Best match within +-60 seconds. */
export function locate(samples: number[], lecture: string, near: number) {
  const from = Math.max(0, Math.floor((near - 60) * RATE));
  const buffer = Buffer.alloc((120 * RATE + samples.length) * 4);
  const file = openSync(`${FILES}/${lecture}.f32`, "r");
  const bytes = readSync(file, buffer, 0, buffer.length, from * 4);
  closeSync(file);
  const original = new Float32Array(buffer.buffer, buffer.byteOffset, Math.floor(bytes / 4));

  let energy = 0;
  for (let i = 0; i < samples.length; i++) energy += original[i] ** 2;
  const own = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0));
  let best = { position: 0, match: -1 };
  for (let offset = 0; offset + samples.length < original.length; offset++) {
    let product = 0;
    for (let i = 0; i < samples.length; i++) product += samples[i] * original[offset + i];
    const match = product / (own * Math.sqrt(energy) || 1);
    if (match > best.match) best = { position: (from + offset) / RATE, match };
    energy += original[offset + samples.length] ** 2 - original[offset] ** 2;
  }
  return best;
}
