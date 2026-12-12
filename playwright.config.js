const { defineConfig, devices } = require('@playwright/test');
const os = require('os'), path = require('path');

const PORT = 4173;
module.exports = defineConfig({
  testDir: './e2e',
  timeout: 30000,
  retries: process.env.CI ? 1 : 0,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: { baseURL: `http://localhost:${PORT}`, trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  // Builds the site and starts the Flask backend on a throw-away database.
  webServer: {
    command: 'node frontend/scripts/build.js && python -m backend.app',
    url: `http://localhost:${PORT}/index.html`,
    reuseExistingServer: false,
    env: { PORT: String(PORT), INSTANCE_DIR: path.join(os.tmpdir(), `fintrack-e2e-${process.pid}`), FACE_MODE: '0',
           RATE_LIMIT_SCALE: '1000' }   // the suite signs up dozens of users from one address
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    { name: 'firefox', use: { ...devices['Desktop Firefox'] } },
    { name: 'webkit', use: { ...devices['Desktop Safari'] } }
  ]
});
