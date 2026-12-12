import { defineConfig, devices } from "@playwright/test";

// Browser smoke tests against the real app with every external service faked
// (see tests/e2e/server.py). Build the SPA into backend/static first:
//   npm run build:static && npm run test:e2e
const port = Number(process.env.E2E_PORT ?? 8765);
const invitePort = Number(process.env.E2E_INVITE_PORT ?? 8766);
const python = process.env.E2E_PYTHON ?? "../.venv/bin/python";
const ci = Boolean(process.env.CI);

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  fullyParallel: false,
  workers: 1,
  forbidOnly: ci,
  retries: ci ? 1 : 0,
  reporter: ci ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop-1280", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } },
    {
      name: "mobile-360",
      use: { ...devices["Desktop Chrome"], viewport: { width: 360, height: 780 }, isMobile: true, hasTouch: true },
    },
  ],
  webServer: [
    {
      command: `${python} ../tests/e2e/server.py --port ${port} --auth-dir e2e/.auth`,
      url: `http://127.0.0.1:${port}/health`,
      reuseExistingServer: !ci,
      timeout: 60_000,
      stdout: "pipe",
      stderr: "pipe",
    },
    {
      command: `${python} ../tests/e2e/server.py --port ${invitePort} --auth-dir e2e/.auth/invite --invite-only --invite-daily-limit 6`,
      url: `http://127.0.0.1:${invitePort}/auth/config`,
      reuseExistingServer: !ci,
      timeout: 60_000,
      stdout: "pipe",
      stderr: "pipe",
    },
  ],
});
