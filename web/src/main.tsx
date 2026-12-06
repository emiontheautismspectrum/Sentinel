import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import 'maplibre-gl/dist/maplibre-gl.css';
import '@/shared/styles/index.css';
import { App } from '@/app/App';
import { resolveApiMode } from '@/shared/api/mode';
import { readStoredLocale } from '@/shared/i18n';
import { applyPerfAttribute } from '@/shared/lib/device';

// Язык документа выставляется до первого рендера: английский по умолчанию, явный выбор пользователя сохраняется.
document.documentElement.lang = readStoredLocale();
applyPerfAttribute();

/** В режиме mock перехватываем запросы к /api/v1 через MSW — приложение не знает, что бэкенда нет. */
async function boot() {
  if (import.meta.env.VITE_STANDALONE) {
    const { installStandaloneApi } = await import('@/mocks/standalone');
    installStandaloneApi();
  } else {
    // Источник данных: бэкенд, если он отвечает (режим auto) или задан явно; иначе демо-данные.
    await resolveApiMode();
    if (import.meta.env.DEV && import.meta.env.VITE_MSW === '1') {
      // Для отладки сети: MSW с service worker (видны во вкладке Network). Запуск ждёт регистрации воркера.
      const { worker } = await import('@/mocks/browser');
      try {
        await worker.start({ onUnhandledFrame: 'bypass', quiet: true, serviceWorker: { url: `${import.meta.env.BASE_URL}mockServiceWorker.js` } });
      } catch {
        const { installInPageApi } = await import('@/mocks/inpage');
        installInPageApi();
      }
    } else {
      // Мок живёт внутри страницы и отвечает только на /api/v1/*: участки и демо-режим, запросы к бэкенду (/api/*) идут в сеть.
      // Воркер, оставшийся от прежних запусков, снимаем: он только тратит время на проверку обновления.
      void navigator.serviceWorker?.getRegistrations().then((rs) => rs.forEach((r) => void r.unregister())).catch(() => {});
      const { installInPageApi } = await import('@/mocks/inpage');
      installInPageApi();
    }
  }
  createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);
}
boot();
