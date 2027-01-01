import { defineConfig } from '@playwright/test';

// Separate ports, so these tests never touch a backend or dev server you have running.
const BACKEND_PORT = 8010;
const FRONTEND_PORT = 5173; // must be an origin the backend allows
const API_URL = `http://127.0.0.1:${BACKEND_PORT}`;
// Activating a virtual environment sets VIRTUAL_ENV and puts its `python` first. Without one, uv finds it.
const PYTHON = process.env.VIRTUAL_ENV ? 'python' : 'uv run python';

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 90_000,
  workers: 1,
  use: {
    baseURL: `http://localhost:${FRONTEND_PORT}`,
    // Set PLAYWRIGHT_CHANNEL=chrome to use an installed Chrome instead of Playwright's browser.
    channel: process.env.PLAYWRIGHT_CHANNEL,
  },
  webServer: [
    {
      command: `${PYTHON} ../frontend/tests/e2e/offline_backend.py ${BACKEND_PORT}`,
      cwd: '../backend',
      url: `${API_URL}/health`,
      timeout: 120_000,
      reuseExistingServer: false,
    },
    {
      command: `npx vite --port ${FRONTEND_PORT} --strictPort`,
      url: `http://localhost:${FRONTEND_PORT}`,
      env: { VITE_API_URL: API_URL },
      reuseExistingServer: false,
    },
  ],
});
