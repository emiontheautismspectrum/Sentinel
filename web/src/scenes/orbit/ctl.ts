import * as THREE from 'three';
import type { BeaconId } from './geo';

/** Общее изменяемое состояние сцены. Меняется из GSAP, обработчиков и useFrame без перерисовок React. */
export interface OrbitCtl {
  scroll: number; // 0..1 — прогресс прокрутки первого экрана
  dive: number; // 0..1 — подлёт к Ташкенту при старте
  active: BeaconId;
  pointer: { x: number; y: number }; // -1..1
  sat: { x: number; y: number; dragging: boolean };
  beacon: Record<BeaconId, THREE.Vector3>; // мировые координаты маяков
  satWorld: THREE.Vector3;
  labels: Partial<Record<BeaconId | 'sat', HTMLElement | null>>;
  onActive?: (id: BeaconId) => void;
  onSelect?: () => void; // нажатие на целевую территорию
  scanPulse: number; // 0..1 — вспышка луча при смене сектора
  beaconHover: boolean;
}

export const createCtl = (): OrbitCtl => ({
  scroll: 0, dive: 0, active: 'tashkent', pointer: { x: 0, y: 0 },
  sat: { x: 3.2, y: 2.35, dragging: false },
  beacon: { tashkent: new THREE.Vector3() },
  satWorld: new THREE.Vector3(), labels: {}, scanPulse: 0, beaconHover: false,
});

// Композиция кадра: Земля огромная, снизу виден её изгиб; Солнце восходит из-за левого края.
export const EARTH_C = new THREE.Vector3(0, -22.6, -14);
// Solar disc, illumination and reflections share a single distant direction.
export const SUN_POS = new THREE.Vector3(-0.9, 0.3, 0.32).normalize().multiplyScalar(90);
export const MOON_POS = new THREE.Vector3(15.5, 7.6, -26);
// Куда на экране «прицеливается» центр карты (мировая точка у поверхности)
export const MAP_TARGET = new THREE.Vector3(1.3, -2.35, -3.6);

// Направление света на Землю: низкое солнце слева. Оно подчёркивает рельеф и оставляет терминатор у правого края кадра.
export const LIGHT_DIR = new THREE.Vector3(-0.9, 0.3, 0.32).normalize();
