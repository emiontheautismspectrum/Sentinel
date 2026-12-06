import * as THREE from 'three';

export const EARTH_R = 22;

/** Широта/долгота → точка на сфере. Долгота отсчитывается от +Z к +X; в точке (0,0) восток = +X, север = +Y. */
export function llToVec(lat: number, lon: number, r = 1): THREE.Vector3 {
  const la = (lat * Math.PI) / 180, lo = (lon * Math.PI) / 180;
  return new THREE.Vector3(Math.cos(la) * Math.sin(lo), Math.sin(la), Math.cos(la) * Math.cos(lo)).multiplyScalar(r);
}

/** Локальный базис (восток, север, вверх) в точке. */
export function basisAt(lat: number, lon: number) {
  const la = (lat * Math.PI) / 180, lo = (lon * Math.PI) / 180;
  const E = new THREE.Vector3(Math.cos(lo), 0, -Math.sin(lo));
  const N = new THREE.Vector3(-Math.sin(la) * Math.sin(lo), Math.cos(la), -Math.sin(la) * Math.cos(lo));
  const U = new THREE.Vector3().crossVectors(E, N);
  return { E, N, U };
}

/** Фрагмент карты Центральной Азии в равнопромежуточной проекции (градусы). */
export const REGION = { lonW: 53.5, lonE: 77.5, latS: 35.0, latN: 48.0 };
export const CENTER = { lat: 41.6, lon: 65.5 };

export type BeaconId = 'tashkent';
export interface Beacon { id: BeaconId; lat: number; lon: number }
/** Единственная цель: демонстрационная территория проекта находится в окрестностях Ташкента. */
export const BEACONS: Beacon[] = [{ id: 'tashkent', lat: 41.27, lon: 69.2 }];

/** Крупные города Узбекистана (приблизительные реальные координаты). */
export const CITIES: { key: string; lat: number; lon: number; label?: boolean }[] = [
  { key: 'pages.city_tashkent', lat: 41.3, lon: 69.24, label: false },
  { key: 'pages.city_samarkand', lat: 39.65, lon: 66.96, label: true },
  { key: 'pages.city_bukhara', lat: 39.77, lon: 64.42, label: true },
  { key: 'pages.city_nukus', lat: 42.46, lon: 59.61, label: true },
  { key: 'pages.city_urgench', lat: 41.55, lon: 60.63, label: true },
  { key: 'pages.city_andijan', lat: 40.78, lon: 72.34, label: true },
  { key: 'pages.city_navoi', lat: 40.1, lon: 65.38, label: false },
  { key: 'pages.city_karshi', lat: 38.86, lon: 65.79, label: false },
  { key: 'pages.city_termez', lat: 37.22, lon: 67.28, label: true },
];
