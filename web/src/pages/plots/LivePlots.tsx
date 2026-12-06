import { useEffect, useMemo, useRef, useState } from 'react';
import type { GeoJSONSource, Map as MlMap } from 'maplibre-gl';
import { ArrowDownRight, ArrowUpRight, Layers, Minus } from 'lucide-react';
import { Header } from '@/widgets/header/Header';
import { usePageTitle } from '@/shared/hooks/usePageTitle';
import { P } from '@/shared/lib/palette';
import { cn } from '@/shared/lib/cn';
import { fmtNdvi, fmtDateShort } from '@/shared/lib/format';
import { useT } from '@/shared/i18n';
import { usePlots } from '@/entities/loss/hooks';
import type { LivePlot } from '@/entities/loss/model';
import { BaseMap } from '@/pages/monitoring/BaseMap';
import { Card, Empty, ErrorBox, Spinner, fmtHa } from '@/pages/monitoring/ui';
import { BackendError } from '@/shared/api/backend';

/** Colour by how fast NDVI falls (graded yellow -> red); stable plots stay muted. "High/Medium" is only a rank among falling plots. */
const severity = (p: LivePlot) => (p.trendPer30d === null || p.trendPer30d > -0.005 ? 0 : Math.min(1, -p.trendPer30d / 0.15));
const sevColor = (p: LivePlot) => { const s = severity(p); return s === 0 ? P.extra : `hsl(${Math.round(50 - 50 * s)} 85% 55%)`; };
const prKey = { high: 'prHigh', medium: 'prMedium', low: 'prLow' } as const;
const kindKey: Record<string, string> = { cropland: 'kindCropland', grassland: 'kindGrassland', tree_cover: 'kindTree', trees: 'kindTree', forest: 'kindTree', shrubland: 'kindShrubland', bare: 'kindBare', wetland: 'kindWetland' };

function Trend({ v }: { v: number | null }) {
  if (v === null) return <span className="text-fg-3">—</span>;
  const Icon = v > 0.005 ? ArrowUpRight : v < -0.005 ? ArrowDownRight : Minus;
  return <span className={cn('inline-flex items-center gap-1 tabular-nums', v < -0.005 ? 'text-alert' : v > 0.005 ? 'text-ok' : 'text-fg-3')}><Icon aria-hidden className="size-3.5" />{(v > 0 ? '+' : '') + fmtNdvi(v)}</span>;
}

/** Линия NDVI по датам: плоский SVG без библиотек. */
function Dynamics({ points }: { points: LivePlot['dynamics'] }) {
  const { t } = useT();
  if (points.length < 2) return <p className="text-sm text-fg-3">—</p>;
  const w = 320, h = 120, pad = 22, ys = points.map((p) => p.ndvi), lo = Math.min(...ys, 0), hi = Math.max(...ys, 0.01);
  const x = (i: number) => pad + (i / (points.length - 1)) * (w - pad * 2), y = (v: number) => h - pad - ((v - lo) / (hi - lo || 1)) * (h - pad * 2);
  const d = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(p.ndvi).toFixed(1)}`).join(' ');
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={t('monitoring.lpDynamics')} className="w-full">
      <line x1={pad} y1={y(lo)} x2={w - pad} y2={y(lo)} stroke="var(--color-extra)" strokeOpacity=".4" />
      <path d={d} fill="none" stroke="var(--color-accent)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
      {points.map((p, i) => <circle key={`${p.date}-${i}`} cx={x(i)} cy={y(p.ndvi)} r="3" fill="var(--color-bg)" stroke="var(--color-accent)" strokeWidth="1.5" />)}
      <text x={pad} y={h - 4} fontSize="9" fill="var(--color-text-muted)">{fmtDateShort(points[0].date)}</text>
      <text x={w - pad} y={h - 4} fontSize="9" textAnchor="end" fill="var(--color-text-muted)">{fmtDateShort(points[points.length - 1].date)}</text>
      <text x={pad} y="10" fontSize="9" fill="var(--color-text-muted)">{fmtNdvi(hi)}</text>
    </svg>
  );
}

function PlotsMap({ plots, selected, onSelect }: { plots: LivePlot[]; selected: string | null; onSelect: (id: string) => void }) {
  const { t } = useT();
  const map = useRef<MlMap | null>(null);
  const fc = useMemo(() => ({ type: 'FeatureCollection' as const, features: plots.map((p) => ({ type: 'Feature' as const, properties: { id: p.id, color: sevColor(p) }, geometry: p.geometry })) }), [plots]);
  const bounds = useMemo(() => {
    const pts = plots.flatMap((p) => (p.geometry.type === 'Polygon' ? p.geometry.coordinates.flat() : p.geometry.coordinates.flat(2)));
    return pts.length ? ([Math.min(...pts.map((q) => q[0])), Math.min(...pts.map((q) => q[1])), Math.max(...pts.map((q) => q[0])), Math.max(...pts.map((q) => q[1]))] as [number, number, number, number]) : undefined;
  }, [plots]);
  const onReady = (m: MlMap) => {
    map.current = m;
    m.addSource('plots', { type: 'geojson', data: fc });
    m.addLayer({ id: 'plots-fill', type: 'fill', source: 'plots', paint: { 'fill-color': ['get', 'color'], 'fill-opacity': ['case', ['==', ['get', 'id'], selected ?? ''], 0.7, 0.4] } });
    m.addLayer({ id: 'plots-line', type: 'line', source: 'plots', paint: { 'line-color': ['get', 'color'], 'line-width': ['case', ['==', ['get', 'id'], selected ?? ''], 3, 1] } });
    m.on('click', 'plots-fill', (e) => { const id = e.features?.[0]?.properties?.id; if (id !== undefined) onSelect(String(id)); });
    m.on('mouseenter', 'plots-fill', () => { m.getCanvas().style.cursor = 'pointer'; });
    m.on('mouseleave', 'plots-fill', () => { m.getCanvas().style.cursor = ''; });
    return () => { map.current = null; };
  };
  useEffect(() => {
    const m = map.current;
    if (!m?.getLayer('plots-fill')) return;
    (m.getSource('plots') as GeoJSONSource).setData(fc);
    m.setPaintProperty('plots-fill', 'fill-opacity', ['case', ['==', ['get', 'id'], selected ?? ''], 0.7, 0.4]);
    m.setPaintProperty('plots-line', 'line-width', ['case', ['==', ['get', 'id'], selected ?? ''], 3, 1]);
  }, [fc, selected]);
  return <BaseMap className="size-full" bounds={bounds} ariaLabel={t('monitoring.lpTitle')} onReady={onReady} />;
}

export default function LivePlots() {
  const { t } = useT();
  usePageTitle(t('monitoring.lpTitle'));
  const q = usePlots();
  const [selected, setSelected] = useState<string | null>(null);
  const [kf, setKf] = useState<string | null>(null);
  const all = q.data?.plots ?? [];
  const norm = (k: string) => k.trim().toLowerCase().replace(/[\s-]+/g, '_');
  const groupOf = (k: string) => kindKey[norm(k)] ?? k;
  const groups = [...new Set(all.map((p) => groupOf(p.kind)))];
  const eff = kf ?? (groups.includes('kindTree') ? 'kindTree' : 'all');
  const plots = eff === 'all' ? all : all.filter((p) => groupOf(p.kind) === eff);
  const cur = plots.find((p) => p.id === selected) ?? plots[0];
  const kind = (k: string) => (kindKey[norm(k)] ? t(`monitoring.${kindKey[norm(k)]}`) : k);

  let body;
  if (q.isPending) body = <div className="py-20 text-center"><Spinner label={t('monitoring.lpComputing')} /><p className="font-medium">{t('monitoring.lpComputing')}</p><p className="mt-1 text-sm text-fg-2">{t('monitoring.lpComputingText')}</p></div>;
  else if (q.isError) body = q.error instanceof BackendError && q.error.code === 'no_scenes' ? <Empty title={t('monitoring.lpNoScenes')} /> : <ErrorBox error={q.error} onRetry={() => q.refetch()} />;
  else if (!plots.length) body = <Empty icon={<Layers className="size-6" />} title={t('monitoring.lpEmpty')} />;
  else body = (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
      <ol aria-label={t('monitoring.lpListAria')} className="max-h-[36rem] overflow-y-auto rounded-lg border border-line bg-bg-2">
        {plots.map((p) => (
          <li key={p.id} className="border-t border-line first:border-t-0">
            <button type="button" aria-pressed={cur?.id === p.id} onClick={() => setSelected(p.id)}
              className={cn('flex w-full cursor-pointer items-center gap-3 px-4 py-3 text-left transition-colors duration-150', cur?.id === p.id ? 'bg-bg' : 'hover:bg-bg/60')}>
              <span className="w-6 shrink-0 text-sm tabular-nums text-fg-3">{p.rank}</span>
              <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{kind(p.kind)}</span><span className="text-xs text-fg-3">{fmtHa(p.areaHa)} ha · NDVI {p.ndvi !== null ? fmtNdvi(p.ndvi) : '—'}</span></span>
              <span className="flex flex-col items-end gap-1 text-xs"><Trend v={p.trendPer30d} /><span className="inline-flex items-center gap-1.5 text-fg-2"><i aria-hidden className="size-1.5 rounded-full" style={{ background: sevColor(p) }} />{t(`monitoring.${prKey[p.priority]}`)}</span></span>
            </button>
          </li>
        ))}
      </ol>
      <div className="grid gap-4">
        <div className="relative h-[22rem] overflow-hidden rounded-lg border border-line"><PlotsMap plots={plots} selected={cur?.id ?? null} onSelect={setSelected} /></div>
        {cur && (
          <Card>
            <div className="mb-3 flex flex-wrap items-baseline gap-x-4 gap-y-1"><h2 className="text-base font-semibold">{kind(cur.kind)} · #{cur.rank}</h2><span className="text-sm text-fg-2">{fmtHa(cur.areaHa)} ha</span><span className="text-sm text-fg-2">{t('monitoring.lpTrend')}: <Trend v={cur.trendPer30d} /></span></div>
            <p className="mb-1 text-xs text-fg-3">{t('monitoring.lpDynamics')}</p>
            <Dynamics points={cur.dynamics} />
          </Card>
        )}
        {q.data && q.data.notes.length > 0 && <details className="rounded-lg border border-line bg-bg-2 px-4 py-3 text-sm"><summary className="cursor-pointer font-medium">{t('monitoring.lpNotes')}</summary><ul className="mt-2 list-disc space-y-1 pl-4 text-fg-2">{q.data.notes.map((n) => <li key={n}>{n}</li>)}</ul></details>}
      </div>
    </div>
  );

  return (
    <div className="flex min-h-dvh flex-col">
      <Header />
      <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-5 py-8 md:px-8">
        <h1 className="text-[clamp(1.6rem,3vw,2.2rem)] font-semibold tracking-[-0.02em]">{t('monitoring.lpTitle')}</h1>
        <p className="mt-1.5 max-w-2xl text-fg-2">{t('monitoring.lpLead')}</p>
        <p className="mt-1 mb-4 text-xs text-fg-3">{t('monitoring.lpQuick')}</p>
        {all.length > 0 && (
          <div role="group" aria-label={t('monitoring.lpFilter')} className="mb-4 flex flex-wrap items-center gap-2 text-sm">
            {['all', ...groups].map((g) => (
              <button key={g} type="button" aria-pressed={eff === g} onClick={() => { setKf(g); setSelected(null); }}
                className={cn('cursor-pointer rounded-md px-2.5 py-1 text-[13px] transition-colors duration-150', eff === g ? 'bg-text text-bg' : 'border border-line text-fg-2 hover:text-fg-1')}>
                {g === 'all' ? t('monitoring.distAllCauses') : (g.startsWith('kind') ? t(`monitoring.${g}`) : g)}
              </button>
            ))}
            <span className="text-xs text-fg-3">{t('monitoring.lpSeverity')}</span>
          </div>
        )}
        {body}
      </main>
    </div>
  );
}
