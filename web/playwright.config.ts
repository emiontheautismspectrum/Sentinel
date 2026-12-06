import { defineConfig } from '@playwright/test';

// E2E_URL — прогнать против уже запущенного сервера; иначе собираем и поднимаем preview.
const external = process.env.E2E_URL;
export default defineConfig({
  testDir: './e2e',
  use: { baseURL: external ?? 'http://localhost:4173', channel: process.env.E2E_CHANNEL, viewport: { width: 1440, height: 810 } },
  webServer: external ? undefined : { command: 'npm run build && npm run preview -- --port 4173', port: 4173, reuseExistingServer: true, timeout: 180_000 },
});
