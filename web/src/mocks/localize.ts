/**
 * Мок-бэкенд хранит фикстуры на русском. Настоящий бэкенд отдавал бы текст по заголовку Accept-Language;
 * здесь то же самое делает этот словарь: для `en` русские строки ответа заменяются английскими.
 * Числа, идентификаторы, геометрия и ссылки на изображения не затрагиваются.
 */
const EN: Record<string, string> = {
  'Спутниковые снимки NDVI': 'Satellite NDVI imagery',
  'Участки территории': 'Territory plots',
  'Район Ташкента': 'Tashkent area',
  'Растр NDVI': 'NDVI raster',
  'Вся территория, 800×800 пикселей': 'The whole area, 800×800 pixels',
  'На значения NDVI влияют облачность и сезон съёмки.': 'NDVI values depend on cloud cover and the season of the image.',
  'Порог выделения зон: ΔNDVI ≤ −0,10.': 'Zone threshold: ΔNDVI ≤ −0.10.',
  'Значения 2025 года взяты из растров NDVI.': 'The 2025 values come from the NDVI rasters.',
  'История 2019–2024, погода, выпас и меры — исходные данные расчёта.': 'The 2019–2024 history, weather, grazing and measures are the inputs of the calculation.',
  'Пороги и стоимости мер — расчётные допущения.': 'Thresholds and measure costs are calculation assumptions.',
  'Наблюдение без вложений': 'Monitoring without investment',
  'Ограждение и водопой': 'Fencing and a watering point',
  'Ограничение выпаса и подсев трав': 'Grazing limits and reseeding',
  'Подсев трав': 'Reseeding',
};

const localizeString = (s: string) => EN[s] ?? s.replace(/^Участок (\d+)$/, 'Plot $1');

export function localizeBody(body: unknown, lang: string | null): unknown {
  if (lang !== 'en') return body;
  const walk = (v: unknown): unknown => {
    if (typeof v === 'string') return localizeString(v);
    if (Array.isArray(v)) return v.map(walk);
    if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, walk(x)]));
    return v;
  };
  return walk(body);
}

export const EN_ERRORS = {
  plots: 'Plot data is temporarily unavailable',
  analysis: 'The prepared result is temporarily unavailable',
  pair: 'There is no prepared result for the selected pair of dates',
};
