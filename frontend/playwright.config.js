import { defineConfig } from '@playwright/test'

const windows = process.platform === 'win32'
const python = process.env.PYTHON || (windows ? '.venv\\Scripts\\python' : 'python')

export default defineConfig({
  testDir: 'tests/e2e',
  timeout: 30_000,
  fullyParallel: true,
  workers: 3,
  reporter: 'list',
  outputDir: '../logs/playwright',
  // Edge ships with Windows, so no browser download is needed there.
  use: { baseURL: 'http://127.0.0.1:5174', ...(windows ? { channel: 'msedge' } : {}) },
  webServer: [
    { reuseExistingServer: !process.env.CI, command: `${python} -m tests.e2e_server 5055`, cwd: '..', url: 'http://127.0.0.1:5055/api/health', timeout: 60_000 },
    { reuseExistingServer: !process.env.CI, command: 'npx vite --host 127.0.0.1 --port 5174 --strictPort', env: { API_PROXY_TARGET: 'http://127.0.0.1:5055' }, url: 'http://127.0.0.1:5174', timeout: 60_000 },
  ],
})
