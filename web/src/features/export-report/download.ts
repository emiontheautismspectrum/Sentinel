import type { Analysis } from '@/entities/analysis/model';

/** Скачивание результата в JSON — тот же формат, который понимает интерфейс. */
export function downloadAnalysisJson(a: Analysis) {
  const blob = new Blob([JSON.stringify({ ...a, exportedAt: new Date().toISOString() }, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `uzspace-${a.from}_${a.to}.json`;
  link.click();
  URL.revokeObjectURL(url);
}
