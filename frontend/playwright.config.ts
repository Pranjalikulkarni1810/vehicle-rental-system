import { defineConfig } from "@playwright/test";

// The E2E test expects the API on :8000 (seeded database) and starts the web app itself.
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  use: { baseURL: "http://localhost:5173", trace: "retain-on-failure" },
  webServer: { command: "npm run dev", url: "http://localhost:5173", reuseExistingServer: true, timeout: 120_000 },
});
