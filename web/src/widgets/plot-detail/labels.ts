import type { Action, Band, Cause, Confidence, RecoveryVerdict } from '@/entities/plot/analytics';
import { t } from '@/shared/i18n';
import { fmtNum } from '@/shared/lib/format';

/** Словарь, значения которого переводятся в момент чтения: компоненты с useT() перерисовываются при смене языка. */
function dict<K extends string>(map: Record<K, string>): Record<K, string> {
  const o = {} as Record<K, string>;
  for (const k of Object.keys(map) as K[]) Object.defineProperty(o, k, { get: () => t(map[k]), enumerable: true });
  return o;
}

export const causeLabel = dict<Cause>({ human: 'plots.causeHuman', drought: 'plots.causeDrought', mixed: 'plots.causeMixed', none: 'plots.causeNone' });
export const causeShort = dict<Cause>({ human: 'plots.causeHumanShort', drought: 'plots.causeDroughtShort', mixed: 'plots.causeMixedShort', none: 'plots.causeNoneShort' });
export const confLabel = dict<Confidence>({ low: 'plots.confLow', medium: 'plots.confMedium', high: 'plots.confHigh' });
export const actionLabel = dict<Action>({ invest: 'plots.actInvest', wait: 'plots.actWait', ok: 'plots.actOk' });
export const bandLabel = dict<Band>({ below: 'plots.bandBelow', normal: 'plots.bandNormal', above: 'plots.bandAbove' });
export const verdictLabel = dict<RecoveryVerdict>({ recovered: 'plots.vRecovered', partial: 'plots.vPartial', failed: 'plots.vFailed', too_early: 'plots.vTooEarly', no_intervention: 'plots.vNoInt', nothing_to_restore: 'plots.vNothing' });
/** ММ-ДД → ДД.ММ (сезонные даты в ключах данных). */
export const fmtDM = (md: string) => md.split('-').reverse().join('.');
export const fmtCost = (n: number) => (n >= 1000 ? t('plots.costK', { n: fmtNum(n / 1000, 1) }) : t('plots.costPlain', { n: Math.round(n) }));
