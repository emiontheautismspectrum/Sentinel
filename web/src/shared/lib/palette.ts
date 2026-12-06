/**
 * Цвета для библиотек, которым нужна готовая строка цвета (ECharts, MapLibre, three.js, canvas).
 * Значения читаются из CSS-переменных :root, так что палитра живёт в одном месте (shared/styles/index.css).
 */
const cache = new Map<string, string>();
/** getComputedStyle дорог (пересчёт стилей), а цвета часто читают в цикле отрисовки, поэтому значение запоминаем. */
const read = (name: string) => {
  const hit = cache.get(name);
  if (hit) return hit;
  const v = typeof document === 'undefined' ? '' : getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  if (v) cache.set(name, v);
  return v || 'transparent';
};

export const P = {
  get text() { return read('--color-text'); },
  get muted() { return read('--color-text-muted'); },
  get accent() { return read('--color-accent'); },
  get bg() { return read('--color-bg'); },
  get bg2() { return read('--color-bg-2'); },
  get extra() { return read('--color-extra'); },
  get alert() { return read('--color-alert'); },
  get warn() { return read('--color-warn'); },
  get ok() { return read('--color-ok'); },
};
