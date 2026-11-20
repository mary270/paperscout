// End-to-end tests: the real React app talking to the real Django backend in a browser.
//
// Playwright starts both servers itself, on their own ports (5177 and 8021), so the tests
// never use the dev servers you may have running. The backend gets its own SQLite file
// (DJANGO_DB_PATH), emptied on every run, so the tests never touch db.sqlite3.
//
// PAPERSCOUT_E2E=true makes the backend judge with the fixed stand-ins in
// backend/papers/e2e.py instead of arXiv and Groq: the same answer every time, no tokens.
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig, devices } from '@playwright/test'

const here = path.dirname(fileURLToPath(import.meta.url))
const backendDir = path.resolve(here, '..', 'backend')
const python =
  process.platform === 'win32'
    ? path.join(backendDir, '.venv', 'Scripts', 'python.exe')
    : path.join(backendDir, '.venv', 'bin', 'python')

const API_PORT = 8021
const WEB_PORT = 5177

// migrate creates the tables and flush empties them. The file is not deleted here:
// Playwright loads this config again in each worker, after the server has started.
const database = path.join(os.tmpdir(), 'paperscout-e2e.sqlite3')

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: 'list',
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      command: `"${python}" manage.py migrate --noinput && "${python}" manage.py flush --noinput && "${python}" manage.py runserver 127.0.0.1:${API_PORT} --noreload`,
      cwd: backendDir,
      url: `http://127.0.0.1:${API_PORT}/api/v1/health/`,
      // env replaces the whole environment, so the current one is passed on. Python on
      // Windows needs SYSTEMROOT, for example.
      env: {
        ...process.env,
        DJANGO_DEBUG: 'true',
        DJANGO_DB_PATH: database,
        PAPERSCOUT_E2E: 'true',
      },
      timeout: 120_000,
      reuseExistingServer: false,
    },
    {
      command: `npm run dev -- --port ${WEB_PORT} --strictPort`,
      url: `http://localhost:${WEB_PORT}`,
      // vite.config.js reads API_TARGET, so /api goes to the test backend.
      env: { ...process.env, API_TARGET: `http://127.0.0.1:${API_PORT}` },
      timeout: 120_000,
      reuseExistingServer: false,
    },
  ],
})
