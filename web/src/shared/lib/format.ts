import { intlLocale } from '@/shared/i18n';
const nf = (digits: number, sign = false) =>
  new Intl.NumberFormat(intlLocale(), { minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: sign ? 'exceptZero' : 'auto' });

export const fmtNdvi = (v: number) => nf(2).format(v);
/** Разница со знаком; настоящий минус вместо дефиса. */
export const fmtDelta = (v: number) => nf(2, true).format(v).replace('-', '−');
const fmtWith = (opts: Intl.DateTimeFormatOptions) => (iso: string) => {
  const d = new Date(`${iso}T00:00:00Z`);
  // years below 1000 are input typos ("0008-06-01"): show the raw text instead of a one-digit year
  if (Number.isNaN(d.getTime())) return '';
  if (d.getUTCFullYear() < 1000) return iso;
  return new Intl.DateTimeFormat(intlLocale(), { ...opts, timeZone: 'UTC' }).format(d);
};
const nb = (s: string) => s.replace(/ /g, '\u00A0');
const dateLong = fmtWith({ day: 'numeric', month: 'long', year: 'numeric' });
export const fmtDate = (iso: string) => nb(dateLong(iso));
export const fmtDateShort = fmtWith({ day: 'numeric', month: 'short', year: 'numeric' });
/** Число с заданной точностью и настоящим минусом. */
export const fmtNum = (v: number, digits = 2) => nf(digits).format(v).replace('-', '−');
