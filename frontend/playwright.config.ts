import { defineConfig, devices } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

/**
 * E2E runs against a separate backend instance with its own empty SQLite file:
 * the frontend is built, FastAPI serves it on E2E_PORT (default 8011).
 * DATA_MODE=offline by default (committed snapshot of real data) so the smoke test is deterministic;
 * screenshots use E2E_DATA_MODE=auto to show live data.
 */
const PORT = Number(process.env.E2E_PORT ?? 8011);
const DATA_MODE = process.env.E2E_DATA_MODE ?? "offline";
const dataDir = process.env.E2E_DATA_DIR ?? mkdtempSync(join(tmpdir(), "quizfactory-e2e-"));
process.env.E2E_DATA_DIR = dataDir; // the same folder in every Playwright process

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    locale: "ru-RU",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 960 } } }],
  webServer: {
    command: `npm run build && cd ../backend && .venv/bin/uvicorn app.main:app --port ${PORT}`,
    env: {
      DATABASE_URL: `sqlite:///${dataDir}/e2e.db`,
      DATA_MODE,
      SEED_DEMO: "true",
      LLM_PROVIDER: "none",
    },
    url: `http://127.0.0.1:${PORT}/api/health`,
    timeout: 180_000,
    reuseExistingServer: false,
    stdout: "ignore",
    stderr: "pipe",
  },
});
