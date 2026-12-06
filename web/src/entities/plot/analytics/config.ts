/**
 * ДЕМОНСТРАЦИОННЫЕ ДОПУЩЕНИЯ. Все пороги, веса и стоимости собраны здесь.
 * Они не откалиброваны на реальных данных и не утверждены ответственным за данные (см. PLAN_4_IDEI.md, раздел 12).
 */
export const CFG = {
  signature: {
    sigmaK: 1.5, // ширина коридора нормы в σ
    minBand: 0.03, // коридор не уже ±0,03 NDVI
    minYears: 3, // меньше лет — норма не считается
    summerIdx: [2, 3, 4], // даты июль–август (12.07, 05.08, 28.08)
    regionGap: 0.08, // «ниже/выше средней по территории», NDVI
  },
  attribution: {
    minDrop: 0.04, // снижение лета от своей нормы, при котором ищем причину
    syncDrop: 0.03, // другой участок «тоже снизился»
    weights: { weather: 0.25, sync: 0.2, local: 0.15, abrupt: 0.15, boundary: 0.1, grazing: 0.15 },
    mixedMargin: 0.2, // разница оценок меньше — «смешанная причина»
    high: 0.5, medium: 0.3, // границы уверенности по разнице оценок
    weatherScale: 0.1, // относительное влияние погоды, дающее «полную» засуху
    localScale: 0.12, abruptScale: 0.15, boundaryScale: 0.15, grazingScale: 0.3,
  },
  // ratioOk ниже 1: у участков есть естественные различия, поэтому отставание от контроля целиком не закрывается даже при полном успехе
  recovery: { beforeYears: 2, effectOk: 0.04, ratioOk: 0.6, effectPartial: 0.02, ratioPartial: 0.25, minGap: 0.02 },
  priority: {
    severityScale: 0.25,
    recoverability: { human: 0.9, mixed: 0.5, drought: 0.15, none: 0 },
    measureByCause: { human: 'grazing_limit', mixed: 'reseeding', drought: 'monitoring', none: 'monitoring' },
  },
} as const;

/** Ожидаемое относительное влияние погоды на NDVI за год: осадки и жара (допущение). */
export const weatherEffect = (precipIndex: number, tempAnomaly: number) => 0.4 * (precipIndex / 100) - 0.02 * tempAnomaly;
