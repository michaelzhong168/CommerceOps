import { mkdirSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig } from "@playwright/test";

const url = "http://127.0.0.1:8016";
const base = process.env.COMMERCEOPS_TEST_TEMP ?? tmpdir();
mkdirSync(base, { recursive: true });
const directory = mkdtempSync(join(base, "commerceops-e2e-"));
process.env.COMMERCEOPS_TEST_TEMP = directory;

export default defineConfig({
  testDir: "tests",
  use: {
    baseURL: url,
    browserName: "chromium",
    launchOptions: { executablePath: process.env.COMMERCEOPS_CHROMIUM },
  },
  webServer: {
    command: "uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8016",
    cwd: "../../backend",
    env: { COMMERCEOPS_DB: join(directory, "workspace.sqlite3") },
    url,
    timeout: 30000,
  },
});
