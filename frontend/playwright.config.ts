import { defineConfig, devices } from "@playwright/test";

// Runs in the Chrome installed on this computer, against the real containers.
// Started by scripts/check_m5.sh, which prepares the files the tests upload.
export default defineConfig({
  testDir: "e2e",
  timeout: 150_000,
  workers: 3,
  fullyParallel: true,
  reporter: "list",
  use: { baseURL: "http://127.0.0.1:3000", channel: "chrome", trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { viewport: { width: 1100, height: 900 } }, grepInvert: /@phone/ },
    { name: "phone", use: { ...devices["Pixel 7"], channel: "chrome" }, grep: /@phone/ },
  ],
});
