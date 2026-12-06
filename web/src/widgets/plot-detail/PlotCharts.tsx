import { P } from '@/shared/lib/palette';
import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { LegacyGridContainLabel } from 'echarts/features';
import { BarChart, LineChart } from 'echarts/charts';
import { GridComponent, MarkAreaComponent, MarkLineComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { Recovery, YearStatus } from '@/entities/plot/analytics';
import type { Weather } from '@/entities/plot/model';
import { fmtNdvi } from '@/shared/lib/format';
import { fmtDM } from './labels';
import { useT } from '@/shared/i18n';

echarts.use([LegacyGridContainLabel, LineChart, BarChart, GridComponent, TooltipComponent, MarkLineComponent, MarkAreaComponent, CanvasRenderer]);
const FONT = 'Poppins, Onest Variable, system-ui, sans-serif';
const tip = { backgroundColor: P.text, borderWidth: 0, textStyle: { color: P.bg, fontSize: 12, fontFamily: FONT } };
const axis = { color: P.muted, fontSize: 11 };

function useChart(build: (c: echarts.ECharts) => void, deps: unknown[]) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const chart = echarts.init(el.current!, undefined, { renderer: 'canvas' });
    build(chart);
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(el.current!);
    return () => { ro.disconnect(); chart.dispose(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return el;
}

/** Сезон участка: коридор собственной нормы, линия нормы и факт выбранного года. */
export function SignatureChart({ status, dates, label, others = [] }: { status: YearStatus; dates: string[]; label: string; others?: number[][] }) {
  const { t, locale } = useT();
  const { signature: s, observed } = status;
  const el = useChart((c) => c.setOption({
    textStyle: { fontFamily: FONT }, animationDuration: 500, animationEasing: 'cubicOut',
    grid: { left: 6, right: 14, top: 14, bottom: 4, containLabel: true },
    tooltip: { trigger: 'axis', ...tip, formatter: (p: { dataIndex: number }[]) => { const i = p[0].dataIndex; return `${fmtDM(dates[i])}<br/>${t('plots.chFact')}: <b>${fmtNdvi(observed[i])}</b><br/>${t('plots.chNorm')}: ${fmtNdvi(s.norm[i])}<br/>${t('plots.chCorridor')}: ${fmtNdvi(s.low[i])}–${fmtNdvi(s.high[i])}`; } },
    xAxis: { type: 'category', data: dates.map(fmtDM), boundaryGap: false, axisLine: { lineStyle: { color: P.extra } }, axisTick: { show: false }, axisLabel: axis },
    yAxis: { type: 'value', min: 0, max: 0.9, splitNumber: 3, axisLabel: { ...axis, formatter: (v: number) => fmtNdvi(v) }, splitLine: { lineStyle: { color: P.bg2 } } },
    series: [
      ...others.map((v) => ({ type: 'line', data: v, symbol: 'none', silent: true, lineStyle: { color: P.muted, width: 1, opacity: 0.35 } })),
      { type: 'line', stack: 'band', data: s.low, symbol: 'none', lineStyle: { opacity: 0 }, silent: true },
      { type: 'line', stack: 'band', data: s.high.map((h, i) => h - s.low[i]), symbol: 'none', lineStyle: { opacity: 0 }, areaStyle: { color: 'rgba(124,192,85,0.2)' }, silent: true },
      { type: 'line', data: s.norm, symbol: 'none', lineStyle: { color: P.muted, type: 'dashed', width: 1.5 }, silent: true },
      { type: 'line', data: observed, symbolSize: 7, lineStyle: { color: status.status === 'below' ? P.alert : P.text, width: 2.5 }, itemStyle: { color: status.status === 'below' ? P.alert : P.text } },
    ],
  }), [status, dates, others, locale]);
  return <div ref={el} role="img" aria-label={t('plots.chSignatureAlt', { label, items: observed.map((v, i) => t('plots.chSignatureItem', { date: fmtDM(dates[i]), a: fmtNdvi(v), b: fmtNdvi(s.norm[i]) })).join('; ') })} className="h-[190px] w-full" />;
}

/** Осадки по годам (% нормы); выбранный год выделен. */
export function WeatherChart({ weather, year }: { weather: Weather[]; year: number }) {
  const { t, locale } = useT();
  const el = useChart((c) => c.setOption({
    textStyle: { fontFamily: FONT }, animationDuration: 400,
    grid: { left: 6, right: 6, top: 18, bottom: 4, containLabel: true },
    tooltip: { trigger: 'item', ...tip, formatter: (p: { name: string; value: number }) => t('plots.chRainTip', { name: p.name, p: `${p.value > 0 ? '+' : '−'}${Math.abs(p.value)}` }) },
    xAxis: { type: 'category', data: weather.map((w) => String(w.year)), axisTick: { show: false }, axisLine: { lineStyle: { color: P.extra } }, axisLabel: axis },
    yAxis: { type: 'value', min: -60, max: 30, splitNumber: 3, axisLabel: { ...axis, formatter: (v: number) => `${v}%` }, splitLine: { lineStyle: { color: P.bg2 } } },
    series: [{ type: 'bar', barWidth: 16, data: weather.map((w) => ({ value: w.precipIndex, itemStyle: { color: w.year === year ? (w.precipIndex < 0 ? P.alert : P.ok) : P.extra, borderRadius: 2 } })) }],
  }), [weather, year, locale]);
  return <div ref={el} role="img" aria-label={t('plots.chRainAlt', { items: weather.map((w) => `${w.year}: ${w.precipIndex}%`).join('; ') })} className="h-[120px] w-full" />;
}

/** Лето по годам: участок против контроля (участки без мер); отмечена дата меры. */
export function RecoveryChart({ r }: { r: Recovery }) {
  const { t, locale } = useT();
  const el = useChart((c) => c.setOption({
    textStyle: { fontFamily: FONT }, animationDuration: 500, animationEasing: 'cubicOut',
    grid: { left: 6, right: 14, top: 18, bottom: 4, containLabel: true },
    tooltip: { trigger: 'axis', ...tip, valueFormatter: (v: number) => fmtNdvi(v) },
    xAxis: { type: 'category', data: r.years.map((y) => String(y.year)), boundaryGap: false, axisTick: { show: false }, axisLine: { lineStyle: { color: P.extra } }, axisLabel: axis },
    yAxis: { type: 'value', min: 0.2, max: 0.8, splitNumber: 3, axisLabel: { ...axis, formatter: (v: number) => fmtNdvi(v) }, splitLine: { lineStyle: { color: P.bg2 } } },
    series: [
      { name: t('plots.chPlot'), type: 'line', data: r.years.map((y) => y.plot), symbolSize: 7, lineStyle: { color: P.warn, width: 2.5 }, itemStyle: { color: P.warn },
        markLine: { silent: true, symbol: 'none', label: { formatter: t('plots.chMeasure'), color: P.text, fontSize: 11 }, lineStyle: { color: P.muted, type: 'dashed' }, data: [{ xAxis: String(r.interventionYear) }] },
        markArea: { silent: true, data: [
          ...(r.beforeYears.length ? [[{ xAxis: String(r.beforeYears[0]), itemStyle: { color: 'rgba(154,168,157,0.09)' }, name: t('plots.chBefore') }, { xAxis: String(r.beforeYears.at(-1)) }]] : []),
          ...(r.afterYears.length ? [[{ xAxis: String(r.afterYears[0]), itemStyle: { color: 'rgba(124,192,85,0.10)' }, name: t('plots.chAfter') }, { xAxis: String(r.afterYears.at(-1)) }]] : []),
        ] } },
      { name: t('plots.chControl'), type: 'line', data: r.years.map((y) => y.control), symbolSize: 5, lineStyle: { color: P.muted, width: 2 }, itemStyle: { color: P.muted } },
    ],
  }), [r, locale]);
  return <div ref={el} role="img" aria-label={t('plots.chRecoveryAlt', { items: r.years.map((y) => t('plots.chRecoveryItem', { year: y.year, a: fmtNdvi(y.plot), b: fmtNdvi(y.control) })).join('; ') })} className="h-[190px] w-full" />;
}
