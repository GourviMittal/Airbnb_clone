import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { defineConfig } from "@playwright/test";

const e2eDir =
  process.env.PLAYWRIGHT_E2E_DIR ||
  (process.env.PLAYWRIGHT_E2E_DIR = path.join(os.tmpdir(), `stayscape-e2e-${Date.now()}`));
const e2eDb = path.join(e2eDir, "e2e.db").replace(/\\/g, "/");
const e2eUploads = path.join(e2eDir, "uploads");

fs.mkdirSync(e2eUploads, { recursive: true });

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  use: {
    baseURL: "http://127.0.0.1:3001",
    channel: "chrome",
    headless: true,
    trace: "off",
  },
  webServer: [
    {
      command: "python -m uvicorn app.main:app --host 127.0.0.1 --port 8001",
      cwd: "../backend",
      url: "http://127.0.0.1:8001/api/health",
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        DATABASE_URL: `sqlite:///${e2eDb}`,
        STORAGE_BACKEND: "local",
        UPLOAD_DIR: e2eUploads,
      },
    },
    {
      command: "npx next dev -p 3001 -H 127.0.0.1",
      cwd: ".",
      url: "http://127.0.0.1:3001",
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        NEXT_PUBLIC_API_URL: "http://127.0.0.1:8001",
      },
    },
  ],
});
