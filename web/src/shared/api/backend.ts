import { z } from 'zod';
import { env } from '@/shared/config/env';

/** Ошибка бэкенда в едином формате `{ error: { code, message, ... } }`; сеть и формат — отдельные коды. */
export class BackendError extends Error {
  constructor(message: string, public code: string, public status = 0, public details?: Record<string, unknown>) {
    super(message);
  }
}

const ErrorBody = z.object({ error: z.object({ code: z.string(), message: z.string() }).passthrough() });

export interface BackendResponse<T> { status: number; data: T; /** X-Total-Count у списков */ total: number | null }

interface Options { query?: Record<string, string | number | boolean | undefined>; body?: unknown; signal?: AbortSignal }

/** Заголовок авторизации: токен нужен всем запросам, кроме GET /health. */
const authHeader = (path: string): Record<string, string> => (env.apiToken && path !== '/health' ? { Authorization: `Bearer ${env.apiToken}` } : {});

/** Один вход для всех запросов к UzSpace API: сеть → статус → Zod. `schemas` задаёт разбор по коду ответа. */
export async function backend<T>(
  method: 'GET' | 'POST' | 'PATCH' | 'DELETE',
  path: string,
  schemas: Record<number, z.ZodType<T> | null>,
  { query, body, signal }: Options = {},
): Promise<BackendResponse<T>> {
  const qs = query ? new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)])).toString() : '';
  let res: Response;
  try {
    res = await fetch(`${env.backendUrl}${path}${qs ? `?${qs}` : ''}`, {
      method,
      signal,
      headers: { Accept: 'application/json', ...authHeader(path), ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new BackendError('Cannot reach the server', 'network');
  }
  const json: unknown = res.status === 204 ? null : await res.json().catch(() => null);
  if (!(res.status in schemas)) {
    const e = ErrorBody.safeParse(json);
    if (e.success) throw new BackendError(e.data.error.message, e.data.error.code, res.status, e.data.error as Record<string, unknown>);
    throw new BackendError(res.status === 401 ? 'Authorization required' : `HTTP ${res.status}`, res.status === 401 ? 'unauthorized' : 'http', res.status);
  }
  const total = Number(res.headers.get('X-Total-Count'));
  const schema = schemas[res.status];
  const meta = { status: res.status, total: Number.isFinite(total) && res.headers.has('X-Total-Count') ? total : null };
  if (!schema) return { ...meta, data: undefined as T };
  const parsed = schema.safeParse(json);
  if (!parsed.success) throw new BackendError('Unexpected response format', 'bad_format', res.status);
  return { ...meta, data: parsed.data as T };
}
