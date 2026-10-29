import { randomBytes } from "node:crypto";

import { defineConfig, devices } from "@playwright/test";

const executablePath: string | undefined =
  typeof process.env.RADA_CHROMIUM_PATH === "string" ? process.env.RADA_CHROMIUM_PATH : undefined;

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  workers: 2,
  reporter: [["list"], ["json", { outputFile: "test-results/report.json" }]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://127.0.0.1:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: executablePath ? { executablePath } : {},
  },
  webServer: [
    ...["owner", "office"].map((kind, index) => ({
      command: `npm run dev:${kind}`,
      url: `http://127.0.0.1:${3000 + index}`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        NEXT_PUBLIC_DATA_MODE: "live",
        RADA_API_BASE_URL: "http://127.0.0.1:18000",
        RADA_WEB_ORIGIN: `http://127.0.0.1:${3000 + index}`,
        RADA_SESSION_KEY: randomBytes(32).toString("hex"),
        NEXT_TELEMETRY_DISABLED: "1",
      },
    })),
    {
      command: "node tooling/bff-fixture-server.mjs",
      url: "http://127.0.0.1:18000/health",
      reuseExistingServer: false,
      timeout: 10_000,
    },
  ],
});
