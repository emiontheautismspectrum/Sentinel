import { useMemo, useRef } from 'react';
import { useFrame, useLoader, useThree } from '@react-three/fiber';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import type { OrbitCtl } from './ctl';

/** Модель спутника: public/models/satellite.glb (3,6 тыс. вершин, текстуры 1024). Без файла сцена показывает процедурную модель. */
export const LOCAL_MODEL_URL = '/models/satellite.glb';
export const setupLoader = (loader: GLTFLoader) => { loader.setMeshoptDecoder(MeshoptDecoder); };
const SIZE = 2.5; // длина модели в единицах сцены

export function TripoSatellite({ ctl, url = LOCAL_MODEL_URL }: { ctl: OrbitCtl; url?: string }) {
  const root = useRef<THREE.Group>(null);
  const gl = useThree((s) => s.gl);
  const loaded = useLoader(GLTFLoader, url, setupLoader);
  const model = useMemo(() => {
    const clone = loaded.scene.clone(true);
    const maxAniso = Math.min(4, gl.capabilities.getMaxAnisotropy());
    clone.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return;
      object.castShadow = false;
      object.receiveShadow = false;
      const m = object.material;
      if (m instanceof THREE.MeshStandardMaterial) {
        m.envMapIntensity = 1.25;
        for (const tex of [m.map, m.metalnessMap, m.roughnessMap, m.normalMap]) if (tex) tex.anisotropy = maxAniso;
      }
    });
    // Центрируем и приводим к единому размеру: вращение и положение задаёт внешняя группа
    const bounds = new THREE.Box3().setFromObject(clone);
    const size = bounds.getSize(new THREE.Vector3());
    clone.position.sub(bounds.getCenter(new THREE.Vector3()));
    const wrap = new THREE.Group();
    wrap.add(clone);
    wrap.scale.setScalar(SIZE / (Math.max(size.x, size.y, size.z) || 1));
    return wrap;
  }, [loaded.scene, gl]);

  useFrame(({ clock }) => {
    const g = root.current;
    if (!g) return;
    const t = clock.elapsedTime;
    g.position.set(ctl.sat.x, ctl.sat.y + Math.sin(t * 0.7) * 0.05, -1.2);
    g.rotation.set(ctl.pointer.y * 0.08, t * 0.1, -ctl.pointer.x * 0.08);
    ctl.satWorld.copy(g.position);
  });

  return <group ref={root}><primitive object={model} /></group>;
}
