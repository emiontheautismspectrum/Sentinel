import { area } from '../core';

export const explain = area({
  en: {
    rose: 'rose', fell: 'fell',
    same: 'The average NDVI of the area did not change and is {after}.',
    change: 'The average NDVI of the area {dir} from {before} to {after} ({delta}).',
    noZones: 'The prepared analysis found no plots for additional checking.',
    zoneFell: 'fell by {n}', zoneRose: 'rose by {n}',
    zone: 'On the marked plot the index {zd}. Start the additional check with this plot.',
  },
  ru: {
    rose: 'вырос', fell: 'снизился',
    same: 'Средний NDVI по территории не изменился и составляет {after}.',
    change: 'Средний NDVI по территории {dir} с {before} до {after} ({delta}).',
    noZones: 'Подготовленный анализ не выделил участков для дополнительной проверки.',
    zoneFell: 'снизился на {n}', zoneRose: 'вырос на {n}',
    zone: 'На выделенном участке индекс {zd}. Начните дополнительную проверку с этого участка.',
  },
});
