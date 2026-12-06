import type { Assessment } from '@/entities/plot/analytics';
import { fmtNdvi } from '@/shared/lib/format';
import { fmtCost } from './labels';
import { useT } from '@/shared/i18n';

/** Прозрачный расчёт приоритета: из чего сложилась польза и стоимость. */
export function PriorityBreakdown({ a }: { a: Assessment }) {
  const { t } = useT();
  if (!a.status) return null;
  const rows: [string, string, string][] = [
    [t('plots.pbSeverity'), fmtNdvi(a.severity), t('plots.pbSeverityHint', { anomaly: fmtNdvi(a.status.anomaly) })],
    [t('plots.pbPersistence'), t('plots.pbPersistenceVal', { n: a.status.belowDates }), t('plots.pbPersistenceHint')],
    [t('plots.pbRecover'), fmtNdvi(a.recoverability), t('plots.pbRecoverHint')],
    [t('plots.pbArea'), t('plots.haUnit', { n: a.plot.areaHa }), ''],
    [t('plots.pbBenefit'), fmtNdvi(a.benefit), t('plots.pbBenefitHint')],
    [t('plots.pbCost'), a.action === 'invest' ? fmtCost(a.cost) : '—', a.action === 'invest' ? a.measureLabel : t('plots.pbNoInvest')],
  ];
  return (
    <details className="mt-4 text-sm">
      <summary className="cursor-pointer text-fg-2 transition-colors duration-150 hover:text-fg-1">{t('plots.pbTitle')}</summary>
      <table className="mt-2 w-full"><tbody>{rows.map(([k, v, hint]) => (
        <tr key={k} className="border-t border-line first:border-0 align-top"><th className="w-32 py-1.5 pr-3 text-left font-medium">{k}</th><td className="w-24 py-1.5 text-fg-1">{v}</td><td className="py-1.5 text-xs text-fg-3">{hint}</td></tr>
      ))}</tbody></table>
    </details>
  );
}
