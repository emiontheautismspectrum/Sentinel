import { P } from '@/shared/lib/palette';
import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { LegacyGridContainLabel } from 'echarts/features';
import { LineChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, MarkLineComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { Analysis } from '@/entities/analysis/model';
import { fmtDateShort, fmtNdvi } from '@/shared/lib/format';
import { useT } from '@/shared/i18n';

echarts.use([LegacyGridContainLabel, LineChart, GridComponent, TooltipComponent, MarkLineComponent, CanvasRenderer]);
const FONT = 'Poppins, Onest Variable, system-ui, sans-serif';

/** Сезон: средний NDVI территории и участка по всем датам набора. Выбранные даты отмечены линиями. */
export default function SeasonChart({ analysis }: { analysis: Analysis }) {
  const { t, locale } = useT();
  const el = useRef<HTMLDivElement>(null);
  const { series, from, to, zones } = analysis;
  useEffect(() => {
    const chart = echarts.init(el.current!, undefined, { renderer: 'canvas' });
    const dates = series.map((s) => fmtDateShort(s.date).slice(0, 5));
    const mark = (d: string, name: string) => ({ xAxis: dates[series.findIndex((s) => s.date === d)], label: { formatter: name, color: P.text, fontSize: 11, position: 'insideEndTop' }, lineStyle: { color: '#66746a', type: 'dashed' } });
    chart.setOption({
      textStyle: { fontFamily: FONT },
      animationDuration: 700, animationEasing: 'cubicOut',
      grid: { left: 6, right: 18, top: 18, bottom: 4, containLabel: true },
      tooltip: { trigger: 'axis', backgroundColor: P.text, borderWidth: 0, textStyle: { color: P.bg, fontSize: 12, fontFamily: FONT }, valueFormatter: (v: number) => fmtNdvi(v) },
      xAxis: { type: 'category', data: dates, boundaryGap: false, axisLine: { lineStyle: { color: P.extra } }, axisTick: { show: false }, axisLabel: { color: P.muted, fontSize: 11 } },
      yAxis: { type: 'value', min: 0, max: 0.8, splitNumber: 4, axisLabel: { color: P.muted, fontSize: 11, formatter: (v: number) => fmtNdvi(v) }, splitLine: { lineStyle: { color: P.bg2 } } },
      series: [
        { name: t('workspace.seriesArea'), type: 'line', data: series.map((s) => s.territory), smooth: 0.25, symbolSize: 6, lineStyle: { color: P.ok, width: 2.5 }, itemStyle: { color: P.ok }, markLine: { silent: true, symbol: 'none', data: [mark(from, t('workspace.markBefore')), mark(to, t('workspace.markAfter'))] } },
        ...(zones.length ? [{ name: zones[0].label, type: 'line', data: series.map((s) => s.zone), smooth: 0.25, symbolSize: 6, lineStyle: { color: P.alert, width: 2.5 }, itemStyle: { color: P.alert } }] : []),
      ],
    });
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(el.current!);
    return () => { ro.disconnect(); chart.dispose(); };
  }, [series, from, to, zones, locale]); // eslint-disable-line react-hooks/exhaustive-deps
  const alt = series.map((s) => t('workspace.seasonItem', { date: fmtDateShort(s.date), area: fmtNdvi(s.territory), zone: fmtNdvi(s.zone) })).join('; ');
  return <div ref={el} role="img" aria-label={t('workspace.seasonAlt', { items: alt })} className="h-[150px] w-full" />;
}
