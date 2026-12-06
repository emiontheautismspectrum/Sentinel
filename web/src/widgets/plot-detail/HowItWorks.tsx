import { CFG } from '@/entities/plot/analytics';
import { useT } from '@/shared/i18n';

/** Формулы и допущения прямо в интерфейсе: чтобы вывод можно было проверить и оспорить. */
export function HowItWorks() {
  const { t } = useT();
  const A = CFG.attribution, S = CFG.signature, R = CFG.recovery, P = CFG.priority;
  return (
    <details className="group mt-8 border-t border-line pt-4 text-sm">
      <summary className="cursor-pointer text-fg-2 transition-colors duration-150 hover:text-fg-1">{t('plots.hiTitle')}</summary>
      <div className="mt-3 space-y-3 leading-relaxed text-fg-2">
        <p className="border-l-2 border-straw pl-3 text-straw">{t('plots.hiDemo')}</p>
        <p><b className="text-fg-1">{t('plots.hiNorm')}</b> {t('plots.hiNormText', { k: S.sigmaK, min: S.minBand, gap: S.regionGap })}</p>
        <p><b className="text-fg-1">{t('plots.hiCause')}</b> {t('plots.hiCauseText', { weights: t('plots.wSignals', A.weights as unknown as Record<string, number>), margin: A.mixedMargin, minDrop: A.minDrop })}</p>
        <p><b className="text-fg-1">{t('plots.hiRecovery')}</b> {t('plots.hiRecoveryText', { years: R.beforeYears, ok: R.effectOk, okPct: Math.round(R.ratioOk * 100), partial: R.effectPartial, partialPct: Math.round(R.ratioPartial * 100) })}</p>
        <p><b className="text-fg-1">{t('plots.hiPriority')}</b> {t('plots.hiPriorityText', { human: P.recoverability.human, mixed: P.recoverability.mixed, drought: P.recoverability.drought })}</p>
      </div>
    </details>
  );
}
