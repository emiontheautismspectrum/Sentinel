import { resolveMock } from './api';
import { resolveBackend } from './backend';
import { env } from '@/shared/config/env';

/**
 * Заменяет fetch для /api/v1/*: мок-API работает внутри страницы, без service worker.
 * Это быстрее на первом заходе (нет регистрации воркера) и работает с file://.
 * `transform` позволяет, например, встроить снимки в ответы (автономный HTML).
 */
export function installInPageApi(transform?: (body: unknown) => unknown) {
  const real = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const href = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    // Симулятор UzSpace API: отвечает на /api/*, пока настоящий бэкенд не подключён (env.live === false)
    const bpath = !env.live && !href.includes('/api/v1/') ? new URL(href, 'http://local').pathname.match(/^\/api(\/.*)?$/) : null;
    if (bpath) {
      const u = new URL(href, 'http://local');
      let body: Record<string, unknown> | null = null;
      try { body = init?.body ? JSON.parse(String(init.body)) : null; } catch { body = null; }
      const r = resolveBackend((init?.method ?? 'GET').toUpperCase(), bpath[1] ?? '', u.searchParams, body);
      await new Promise((res) => setTimeout(res, 120));
      return new Response(r.status === 204 ? null : JSON.stringify(transform ? transform(r.body) : r.body), { status: r.status, headers: { 'content-type': 'application/json', ...r.headers } });
    }
    if (!href.includes('/api/v1/')) return real(input, init);
    const headers = new Headers(init?.headers ?? (typeof input === 'object' && 'headers' in input ? input.headers : undefined));
    const r = resolveMock(new URL(href, 'http://local'), !!headers.get('x-demo-fail'), headers.get('accept-language'));
    if (!r) return new Response('{}', { status: 404 });
    if (r.delay) await new Promise((res) => setTimeout(res, r.delay));
    return new Response(JSON.stringify(transform ? transform(r.body) : r.body), { status: r.status, headers: { 'content-type': 'application/json' } });
  };
}
