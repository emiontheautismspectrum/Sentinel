import { t } from '@/shared/i18n';
import { fmtDelta, fmtNdvi } from '@/shared/lib/format';
import type { Analysis } from './model';

/** Пояснение простым языком. Знак — «после минус до». Формулировки берутся из каталога `explain.*`. */
export function explain(m: Analysis['metrics'], zones: Analysis['zones']): string {
  const dir = m.delta > 0 ? t('explain.rose') : t('explain.fell');
  const head =
    m.delta === 0
      ? t('explain.same', { after: fmtNdvi(m.after) })
      : t('explain.change', { dir, before: fmtNdvi(m.before), after: fmtNdvi(m.after), delta: fmtDelta(m.delta) });
  if (zones.length === 0) return `${head} ${t('explain.noZones')}`;
  const z = zones[0];
  const zd = z.delta < 0 ? t('explain.zoneFell', { n: fmtNdvi(Math.abs(z.delta)) }) : t('explain.zoneRose', { n: fmtNdvi(z.delta) });
  return `${head} ${t('explain.zone', { zd })}`;
}
