import { env } from '@/shared/config/env';

/** Отвечает ли на /health именно UzSpace API (а не SPA-сервер, который на любой адрес отдаёт HTML). */
export async function probeBackend(timeoutMs = 1500): Promise<boolean> {
  try {
    const res = await fetch(`${env.backendUrl}/health`, { headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(timeoutMs) });
    if (res.status !== 200 && res.status !== 503) return false;
    const body: unknown = await res.json();
    return typeof body === 'object' && body !== null && ('postgres' in body || 'redis' in body);
  } catch {
    return false;
  }
}

/** Выбирает источник данных на старте: demo (mock), бэкенд (real) или бэкенд, если он отвечает (auto). */
export async function resolveApiMode(): Promise<boolean> {
  env.live = env.apiMode === 'real' || (env.apiMode === 'auto' && (await probeBackend()));
  return env.live;
}
