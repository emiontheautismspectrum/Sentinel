import { t, useLocale } from '@/shared/i18n';
import type { ZodType } from 'zod';
import { demoFlags, env } from '@/shared/config/env';

export class ApiError extends Error {
  constructor(
    message: string,
    public code: string = 'UNKNOWN',
    public status = 0,
    public details?: unknown,
  ) {
    super(message);
  }
}

/** Один клиент для всех запросов: сеть → статус → Zod. Дальше данные идут в адаптеры сущностей. */
export async function getJson<T>(path: string, schema: ZodType<T>, params?: Record<string, string>): Promise<T> {
  const qs = params ? `?${new URLSearchParams(params)}` : '';
  let res: Response;
  try {
    res = await fetch(`${env.apiUrl}${path}${qs}`, {
      headers: { 'Accept-Language': useLocale.getState().locale, ...(demoFlags.failAnalysis ? { 'x-demo-fail': '1' } : {}) },
    });
  } catch {
    throw new ApiError(t('common.errNetwork'), 'NETWORK');
  }
  const body: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const e = (body as { error?: { code?: string; message?: string; details?: unknown } } | null)?.error;
    throw new ApiError(e?.message ?? t('common.errHttp', { status: res.status }), e?.code ?? 'HTTP', res.status, e?.details);
  }
  const parsed = schema.safeParse(body);
  if (!parsed.success) throw new ApiError(t('common.errFormat'), 'BAD_FORMAT', res.status, parsed.error.issues);
  return parsed.data;
}
