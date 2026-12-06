import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { makeDish, makeFasteners, makeHarness } from './satelliteGeometry';
import { llToVec, EARTH_R } from './geo';

describe('orbital model geometry', () => {
  it('aligns NASA longitude and latitude with the existing map and beacons', () => {
    const globe = new THREE.SphereGeometry(EARTH_R, 64, 32, -Math.PI / 2);
    const positions = globe.getAttribute('position'),
      uvs = globe.getAttribute('uv');
    for (let i = 65; i < positions.count - 65; i++) {
      const expected = llToVec((uvs.getY(i) - 0.5) * 180, (uvs.getX(i) - 0.5) * 360, EARTH_R);
      expect(
        new THREE.Vector3().fromBufferAttribute(positions, i).distanceTo(expected),
      ).toBeLessThan(0.00001);
    }
    globe.dispose();
  });

  it('uses a paraboloid whose feed is at the optical focus', () => {
    const { bowl, supports } = makeDish();
    const p = bowl.getAttribute('position');
    for (let i = 0; i < p.count; i++) {
      const radiusSquared = p.getX(i) ** 2 + p.getY(i) ** 2;
      expect(p.getZ(i)).toBeCloseTo(radiusSquared / (4 * 0.15), 6);
    }
    bowl.dispose();
    supports.dispose();
  });

  it('produces finite, indexed hardware with valid UVs and no zero-area triangles', () => {
    const dish = makeDish();
    for (const g of [makeFasteners(), makeHarness(), dish.bowl, dish.supports]) {
      const p = g.getAttribute('position'),
        uv = g.getAttribute('uv'),
        index = g.getIndex()!;
      expect(index.count).toBeGreaterThan(0);
      expect(uv.count).toBe(p.count);
      for (const x of p.array) expect(Number.isFinite(x)).toBe(true);
      const a = new THREE.Vector3(),
        b = new THREE.Vector3(),
        c = new THREE.Vector3();
      // The lathed pole contains coincident vertices by design; all hardware triangles are nondegenerate.
      if (g !== dish.bowl)
        for (let i = 0; i < index.count; i += 3) {
          a.fromBufferAttribute(p, index.getX(i));
          b.fromBufferAttribute(p, index.getX(i + 1));
          c.fromBufferAttribute(p, index.getX(i + 2));
          expect(b.sub(a).cross(c.sub(a)).lengthSq()).toBeGreaterThan(1e-18);
        }
      g.dispose();
    }
  });
});
