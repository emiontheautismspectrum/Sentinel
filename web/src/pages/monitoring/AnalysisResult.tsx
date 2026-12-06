import { useEffect, useMemo, useRef, useState } from 'react';
import type { ImageSource, Map as MlMap } from 'maplibre-gl';
import { ArrowLeft } from 'lucide-react';
import { P } from '@/shared/lib/palette';
import { cn } from '@/shared/lib/cn';
import { Button } from '@/shared/ui/Button';
import { useT } from '@/shared/i18n';
import { useAnalysisResult } from '@/entities/loss/hooks';
import type { LossAnalysis, LossCause } from '@/entities/loss/model';
import { BaseMap } from './BaseMap';
import { Card, ErrorBox, Spinner, Stat, fmtHa, fmtRange } from './ui';

type Layer = 'before' | 'after' | 'loss';
const causeKey: Record<string, string> = { fire: 'causeFire', logging: 'causeLogging', degradation: 'causeDegradation' };
const confKey = { high: 'confHigh', medium: 'confMedium', low: 'confLow' } as const;
export const causeColor = (c: LossCause) => (c === 'fire' ? P.alert : c === 'logging' ? P.warn : c === 'degradation' ? P.extra : P.muted);

const coords = (b: LossAnalysis['layers']['bounds']): [[number, number], [number, number], [number, number], [number, number]] =>
  [[b[0][1], b[1][0]], [b[1][1], b[1][0]], [b[1][1], b[0][0]], [b[0][1], b[0][0]]];

function ResultMap({ a, layer, focus }: { a: LossAnalysis; layer: Layer; focus: number | null }) {
  const { t } = useT();
  const map = useRef<MlMap | null>(null);
  const bounds = useMemo<[number, number, number, number]>(() => [a.layers.bounds[0][1], a.layers.bounds[0][0], a.layers.bounds[1][1], a.layers.bounds[1][0]], [a]);
  const urls = { before: a.layers.beforeRgb, after: a.layers.afterRgb, loss: a.layers.lossMask };

  const apply = (m: MlMap, l: Layer) => {
    (m.getSource('rgb') as ImageSource | undefined)?.updateImage({ url: l === 'before' ? urls.before : urls.after, coordinates: coords(a.layers.bounds) });
    m.setLayoutProperty('loss', 'visibility', l === 'loss' ? 'visible' : 'none');
  };
  const onReady = (m: MlMap) => {
    map.current = m;
    m.addSource('rgb', { type: 'image', url: urls.after, coordinates: coords(a.layers.bounds) });
    m.addSource('loss', { type: 'image', url: urls.loss, coordinates: coords(a.layers.bounds) });
    m.addSource('patches', { type: 'geojson', data: { type: 'FeatureCollection', features: a.patches.map((p, i) => ({ type: 'Feature', properties: { i, color: causeColor(p.cause) }, geometry: p.geometry as never })) } });
    m.addLayer({ id: 'rgb', type: 'raster', source: 'rgb', paint: { 'raster-fade-duration': 0 } });
    m.addLayer({ id: 'loss', type: 'raster', source: 'loss', layout: { visibility: 'none' }, paint: { 'raster-opacity': 0.85, 'raster-fade-duration': 0 } });
    m.addLayer({ id: 'patch-fill', type: 'fill', source: 'patches', paint: { 'fill-color': ['get', 'color'], 'fill-opacity': ['case', ['==', ['get', 'i'], -1], 0.5, 0.28] } });
    m.addLayer({ id: 'patch-line', type: 'line', source: 'patches', paint: { 'line-color': ['get', 'color'], 'line-width': 2 } });
    m.fitBounds(bounds, { padding: 40, duration: 0 });
    apply(m, layer);
    return () => { map.current = null; };
  };
  // Смена слоя и выбранного участка без пересоздания карты
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    apply(m, layer);
    m.setPaintProperty('patch-fill', 'fill-opacity', ['case', ['==', ['get', 'i'], focus ?? -1], 0.55, 0.22]);
    m.setPaintProperty('patch-line', 'line-width', ['case', ['==', ['get', 'i'], focus ?? -1], 4, 2]);
  }, [layer, focus]); // eslint-disable-line react-hooks/exhaustive-deps
  return <BaseMap className="size-full" bounds={bounds} ariaLabel={t('monitoring.resultMapAria')} onReady={onReady} />;
}

export function AnalysisResult({ jobId, onBack }: { jobId: string; onBack: () => void }) {
  const { t } = useT();
  const q = useAnalysisResult(jobId, true);
  const [layer, setLayer] = useState<Layer>('after');
  const [focus, setFocus] = useState<number | null>(null);
  const head = (
    <div className="mb-5 flex flex-wrap items-center gap-3">
      <Button variant="outline" size="sm" onClick={onBack}><ArrowLeft className="size-3.5" />{t('monitoring.back')}</Button>
      <h2 className="text-lg font-semibold">{t('monitoring.resultTitle')}</h2>
    </div>
  );
  if (q.isPending) return <div>{head}<Spinner label={t('common.loading')} /></div>;
  if (q.isError) return <div>{head}<ErrorBox error={q.error} onRetry={() => q.refetch()} /></div>;
  const a = q.data;
  const layers: [Layer, string][] = [['before', 'layerBefore'], ['after', 'layerAfter'], ['loss', 'layerLoss']];
  return (
    <div>
      {head}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="relative h-[24rem] overflow-hidden rounded-lg border border-line lg:h-[32rem]">
          <ResultMap a={a} layer={layer} focus={focus} />
          <div role="group" aria-label={t('monitoring.layersAria')} className="absolute top-3 left-3 flex gap-0.5 rounded-lg bg-bg/90 p-0.5">
            {layers.map(([id, k]) => (
              <button key={id} type="button" aria-pressed={layer === id} onClick={() => setLayer(id)}
                className={cn('cursor-pointer rounded-md px-3 py-1.5 text-[13px] transition-colors duration-150', layer === id ? 'bg-text text-bg' : 'text-fg-2 hover:text-fg-1')}>{t(`monitoring.${k}`)}</button>
            ))}
          </div>
          <div className="pointer-events-none absolute right-3 bottom-3 flex gap-3 rounded-md bg-bg/90 px-3 py-1.5 text-xs text-fg-2">
            {(['fire', 'logging', 'degradation'] as const).map((c) => <span key={c} className="flex items-center gap-1.5"><i className="size-2 rounded-full" style={{ background: causeColor(c) }} />{t(`monitoring.${causeKey[c]}`)}</span>)}
          </div>
        </div>

        <Card className="flex flex-col gap-5">
          <p className="text-xs text-fg-3">{fmtRange(`${a.before.from}/${a.before.to}`)} → {fmtRange(`${a.after.from}/${a.after.to}`)} · {t('monitoring.modelVersion', { v: a.modelVersion })}</p>
          <div className="grid grid-cols-2 gap-5">
            <Stat label={t('monitoring.forestArea')} value={fmtHa(a.stats.forestHa)} unit="ha" />
            <Stat label={t('monitoring.lossArea')} value={fmtHa(a.stats.lossHa)} unit="ha" tone="alert" />
          </div>
          <Stat label={t('monitoring.lossPercent')} value={fmtHa(a.stats.lossPercent)} unit="%" />
          {a.warnings.length > 0 && (
            <div className="rounded-md border border-warn/50 p-3 text-sm"><p className="mb-1 font-medium text-warn">{t('monitoring.warnings')}</p><ul className="list-disc space-y-1 pl-4 text-fg-2">{a.warnings.map((w) => <li key={w}>{w}</li>)}</ul></div>
          )}
          <p className="text-xs text-fg-3">{t('monitoring.causeNote')}</p>
        </Card>
      </div>

      <h3 className="mt-8 mb-3 text-base font-semibold">{t('monitoring.patches')}</h3>
      {a.patches.length === 0 ? <p className="text-sm text-fg-2">{t('monitoring.patchesEmpty')}</p> : (
        <div className="overflow-x-auto rounded-lg border border-line">
          <table className="w-full min-w-[34rem] border-collapse text-sm">
            <thead className="bg-bg-2 text-left font-pixel text-[13px] tracking-[0.08em] text-fg-3 uppercase"><tr><th className="px-4 py-2.5 font-medium">{t('monitoring.colArea')}</th><th className="px-4 py-2.5 font-medium">{t('monitoring.colCause')}</th><th className="px-4 py-2.5 font-medium">{t('monitoring.colConfidence')}</th><th className="px-4 py-2.5 font-medium">{t('monitoring.colEvidence')}</th></tr></thead>
            <tbody>
              {a.patches.map((p, i) => (
                <tr key={i} tabIndex={0} onMouseEnter={() => setFocus(i)} onMouseLeave={() => setFocus(null)} onFocus={() => setFocus(i)} onBlur={() => setFocus(null)}
                  className="cursor-default border-t border-line transition-colors duration-150 hover:bg-bg-2 focus-visible:bg-bg-2">
                  <td className="px-4 py-3 font-medium tabular-nums">{fmtHa(p.areaHa)}</td>
                  <td className="px-4 py-3"><span className="inline-flex items-center gap-2"><i aria-hidden className="size-2 rounded-full" style={{ background: causeColor(p.cause) }} />{p.cause ? t(`monitoring.${causeKey[p.cause]}`) : t('monitoring.causeUnknown')}</span></td>
                  <td className="px-4 py-3 text-fg-2">{p.causeConfidence ? t(`monitoring.${confKey[p.causeConfidence]}`) : '—'}</td>
                  <td className="px-4 py-3 text-fg-2">{p.causeEvidence ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
