import { create } from 'zustand';

export const LOCALES = ['en', 'ru'] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = 'en';
const STORAGE_KEY = 'uzspace-lang';

/** Область каталога: английский — источник истины, русский обязан иметь те же ключи (проверяет TypeScript). */
export function area<const E extends Record<string, string>>(c: { en: E; ru: Record<keyof E, string> }) { return c; }

type Area = { en: Record<string, string>; ru: Record<string, string> };
const catalogs: Record<Locale, Record<string, string>> = { en: {}, ru: {} };

/** Подключает области каталога: ключ становится `область.ключ`. */
export function registerAreas(areas: Record<string, Area>) {
  for (const [name, a] of Object.entries(areas)) for (const l of LOCALES) for (const [k, v] of Object.entries(a[l])) catalogs[l][`${name}.${k}`] = v;
}
export const getCatalog = (l: Locale) => catalogs[l];

/** Только явно сохранённый поддерживаемый язык; всё остальное, включая язык браузера, — английский. */
export function readStoredLocale(): Locale {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    return (LOCALES as readonly string[]).includes(v ?? '') ? (v as Locale) : DEFAULT_LOCALE;
  } catch { return DEFAULT_LOCALE; }
}

export const useLocale = create<{ locale: Locale; setLocale: (l: Locale) => void }>((set) => ({
  locale: readStoredLocale(),
  setLocale: (locale) => {
    try { localStorage.setItem(STORAGE_KEY, locale); } catch { /* приватный режим: выбор живёт до перезагрузки */ }
    document.documentElement.lang = locale;
    set({ locale });
  },
}));

export type Params = Record<string, string | number>;
const fill = (s: string, p?: Params) => (p ? s.replace(/\{(\w+)\}/g, (m, k) => (k in p ? String(p[k]) : m)) : s);

function lookup(locale: Locale, key: string): string | undefined { return catalogs[locale][key] ?? catalogs.en[key]; }

export function translate(locale: Locale, key: string, params?: Params): string {
  const s = lookup(locale, key);
  if (s === undefined) {
    if (import.meta.env.DEV) console.warn(`[i18n] нет ключа: ${key}`);
    return key;
  }
  return fill(s, params);
}

/** Множественное число: ищет `key.one` / `key.few` / `key.many` / `key.other` по правилам языка. */
export function translatePlural(locale: Locale, key: string, n: number, params?: Params): string {
  const rule = new Intl.PluralRules(locale).select(n);
  const k = lookup(locale, `${key}.${rule}`) !== undefined ? `${key}.${rule}` : `${key}.other`;
  return translate(locale, k, { n, ...params });
}

/** Для кода вне React (аналитика, подписи на canvas): читает текущий язык в момент вызова. */
export const t = (key: string, params?: Params) => translate(useLocale.getState().locale, key, params);
export const tn = (key: string, n: number, params?: Params) => translatePlural(useLocale.getState().locale, key, n, params);
/** Есть ли такой ключ в каталоге (например, для кодов ошибок сервера). */
export const hasKey = (key: string) => lookup(useLocale.getState().locale, key) !== undefined;
export const intlLocale = () => (useLocale.getState().locale === 'ru' ? 'ru-RU' : 'en-US');

/** В компонентах: подписка на смену языка. */
export function useT() {
  const locale = useLocale((s) => s.locale);
  return {
    locale,
    t: (key: string, params?: Params) => translate(locale, key, params),
    tn: (key: string, n: number, params?: Params) => translatePlural(locale, key, n, params),
  };
}
