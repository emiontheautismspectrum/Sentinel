import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';

type V3 = [number, number, number];
export function strut(a: V3, b: V3, radius = 0.004) {
  const start = new THREE.Vector3(...a),
    end = new THREE.Vector3(...b);
  const axis = end.clone().sub(start);
  const geometry = new THREE.CylinderGeometry(radius, radius, axis.length(), 6);
  geometry.applyQuaternion(
    new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), axis.normalize()),
  );
  geometry.translate(...start.add(end).multiplyScalar(0.5).toArray());
  return geometry;
}

/** Repeated fasteners share one draw call, including recessed hexagonal heads. */
export function makeFasteners() {
  const pieces: THREE.BufferGeometry[] = [];
  const add = (x: number, y: number, z: number, top = false) => {
    const washer = new THREE.TorusGeometry(0.0105, 0.0025, 4, 8);
    const head = new THREE.CylinderGeometry(0.0075, 0.0075, 0.004, 6, 1, true);
    head.rotateX(Math.PI / 2);
    for (const g of [washer, head]) {
      if (top) g.rotateX(-Math.PI / 2);
      g.translate(x, y, z);
      pieces.push(g);
    }
  };
  for (const z of [-0.464, 0.473]) {
    for (const x of [-0.42, 0.42]) for (const y of [-0.33, -0.11, 0.11, 0.33]) add(x, y, z);
    for (const x of [-0.24, 0, 0.24]) for (const y of [-0.36, 0.36]) add(x, y, z);
    for (const x of [-0.245, 0.245]) for (const y of [-0.17, 0.21]) add(x, y, z);
  }
  for (const x of [-0.35, 0.35]) for (const z of [-0.35, 0, 0.35]) add(x, 0.409, z, true);
  const result = mergeGeometries(pieces)!;
  pieces.forEach((g) => g.dispose());
  return result;
}

export function makeHarness() {
  const pieces: THREE.BufferGeometry[] = [];
  for (const side of [-1, 1]) {
    for (let lane = 0; lane < 2; lane++) {
      const z = 0.12 + lane * 0.025;
      const curve = new THREE.CatmullRomCurve3([
        new THREE.Vector3(side * 0.38, 0.23, 0.46),
        new THREE.Vector3(side * 0.51, 0.2, 0.43),
        new THREE.Vector3(side * 0.56, 0.08, z),
        new THREE.Vector3(side * 0.72, -0.025, z),
        new THREE.Vector3(side * 1.02, -0.025, z),
      ]);
      pieces.push(new THREE.TubeGeometry(curve, 20, 0.006, 6, false));
    }
  }
  const result = mergeGeometries(pieces)!;
  pieces.forEach((g) => g.dispose());
  return result;
}

export function makeDish() {
  // Parabolic reflector: z = r² / 4f, with feed at the actual focus.
  const points = Array.from({ length: 25 }, (_, i) => {
    const r = (i / 24) * 0.23;
    return new THREE.Vector2(r, (r * r) / (4 * 0.15));
  });
  const bowl = new THREE.LatheGeometry(points, 64);
  bowl.rotateX(Math.PI / 2);
  const pieces = [0, 1, 2].map((i) => {
    const a = (i * Math.PI * 2) / 3;
    return strut([Math.cos(a) * 0.224, Math.sin(a) * 0.224, 0.088], [0, 0, 0.15]);
  });
  const supports = mergeGeometries(pieces)!;
  pieces.forEach((g) => g.dispose());
  return { bowl, supports };
}
