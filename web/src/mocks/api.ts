import territory from './fixtures/territory.json';
import dates from './fixtures/dates.json';
import plots from './fixtures/plots.json';
import { EN_ERRORS, localizeBody } from './localize';

// Все подготовленные пары: файлы analysis-<from>_<to>.json подхватываются автоматически.
const files = import.meta.glob('./fixtures/analysis-*.json', { eager: true, import: 'default' });
const analyses: Record<string, unknown> = Object.fromEntries(
  Object.entries(files).map(([path, json]) => [path.match(/analysis-(.+)\.json$/)![1], json]),
);

export interface MockResult { status: number; body: unknown; delay: number }
const err = (status: number, code: string, message: string, details?: unknown): MockResult => ({ status, delay: 0, body: { error: { code, message, details } } });

/** Контракт API поверх локальных фикстур. Используется и MSW (обычная сборка), и встроенным перехватчиком (автономный HTML). */
export function resolveMock(url: URL, failRequested: boolean, lang: string | null = 'ru'): MockResult | null {
  const r = resolveRaw(url, failRequested, lang);
  return r && { ...r, body: localizeBody(r.body, lang) };
}

function resolveRaw(url: URL, failRequested: boolean, lang: string | null): MockResult | null {
  const en = lang === 'en';
  const path = url.pathname.replace(/^.*\/api\/v1/, '');
  if (path === '/territory') return { status: 200, body: territory, delay: 0 };
  if (path === '/dates') return { status: 200, body: dates, delay: 0 };
  if (path === '/plots') return failRequested ? { ...err(503, 'SERVICE_UNAVAILABLE', en ? EN_ERRORS.plots : 'Данные по участкам временно недоступны'), delay: 60 } : { status: 200, body: plots, delay: 60 };
  if (path === '/health') return { status: 200, body: { status: 'ok' }, delay: 0 };
  if (path === '/analyses') {
    const base = failRequested ? err(503, 'SERVICE_UNAVAILABLE', en ? EN_ERRORS.analysis : 'Подготовленный результат временно недоступен') : null;
    if (base) return { ...base, delay: 350 };
    const found = analyses[`${url.searchParams.get('from')}_${url.searchParams.get('to')}`];
    if (!found) return { ...err(404, 'PAIR_UNAVAILABLE', en ? EN_ERRORS.pair : 'Для выбранной пары дат нет подготовленного результата', { availablePairs: dates.pairs }), delay: 350 };
    return { status: 200, body: found, delay: 350 };
  }
  return null;
}
