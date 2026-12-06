export const env = {
  /** mock — демо-данные; real — только бэкенд; auto (по умолчанию) — бэкенд, если он отвечает на /health, иначе демо. */
  apiMode: (import.meta.env.VITE_API_MODE ?? 'auto') as 'mock' | 'real' | 'auto',
  apiUrl: (import.meta.env.VITE_API_URL ?? '/api/v1') as string,
  /** UzSpace API (Go + ML worker, см. openapi.yaml): без завершающего слэша. За Nginx всё лежит под /api. */
  backendUrl: ((import.meta.env.VITE_BACKEND_URL ?? '/api') as string).replace(/\/$/, ''),
  /** Статический токен сервера (API_TOKEN). Попадает в сборку: для публичного сайта используйте прокси, который добавляет заголовок сам. */
  apiToken: (import.meta.env.VITE_API_TOKEN ?? '') as string,
  /** Итог выбора режима на старте: true — данные идут с бэкенда. Выставляет resolveApiMode(). */
  live: false,
};
/** Флаги, которыми демо-режим подсовывает ошибки в запросы (для QA и репетиции питча). */
export const demoFlags = { failAnalysis: false };
