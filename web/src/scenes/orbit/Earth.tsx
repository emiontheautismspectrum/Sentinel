import { currentTier } from '@/shared/lib/device';
import { P } from '@/shared/lib/palette';
import { useEffect, useMemo, useRef } from 'react';
import { useFrame, useLoader, useThree } from '@react-three/fiber';
import type { GLTF } from 'three/examples/jsm/loaders/GLTFLoader.js';
import * as THREE from 'three';
import { BEACONS, CENTER, EARTH_R, REGION, basisAt, llToVec, type BeaconId } from './geo';
import { EARTH_C, LIGHT_DIR, MAP_TARGET, type OrbitCtl } from './ctl';
import { makeRegionTexture } from './world';
import { globeVertex, cloudFragment, atmosphereFragment } from './earthShaders';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import earthUrl from '../../assets/orbit/earth.glb?url';
import surfaceUrl from '../../assets/orbit/earth-surface-2048.webp';
import cloudsUrl from '../../assets/orbit/earth-clouds-2048.webp';

// Загрузка текстур стартует вместе с чанком сцены, параллельно инициализации WebGL
if (currentTier() !== 'none') {
  useLoader.preload(GLTFLoader, earthUrl);
  useLoader.preload(THREE.TextureLoader, [surfaceUrl, cloudsUrl]);
}

/**
 * Модель Земли (timeworx-world-4045.glb, оптимизирована scripts/optimize-earth-glb.py): сфера с равнопромежуточной текстурой,
 * долгота 0° на +X, долгота 90°E на −Z. Приводим к радиусу сцены и поворачиваем в систему llToVec (0° → +Z, 90°E → +X),
 * в которой посчитаны маяки, карта региона и облака.
 */
function prepareEarth(gltf: GLTF, lite: boolean) {
  let mesh: THREE.Mesh | undefined;
  gltf.scene.updateMatrixWorld(true);
  gltf.scene.traverse((o) => { if (!mesh && o instanceof THREE.Mesh) mesh = o; });
  if (!mesh) throw new Error('earth.glb has no mesh');
  const geometry = mesh.geometry.clone();
  geometry.applyMatrix4(mesh.matrixWorld);
  geometry.computeBoundingSphere();
  const k = EARTH_R / geometry.boundingSphere!.radius;
  geometry.applyMatrix4(new THREE.Matrix4().makeRotationY(-Math.PI / 2).multiply(new THREE.Matrix4().makeScale(k, k, k)));
  geometry.computeBoundingSphere();
  const source = (mesh.material as THREE.MeshStandardMaterial).map!;
  let map: THREE.Texture = source;
  if (lite && source.image) {
    // Слабые устройства: 2048 вместо 4096
    const c = document.createElement('canvas'); c.width = 2048; c.height = 1024;
    c.getContext('2d')!.drawImage(source.image as CanvasImageSource, 0, 0, 2048, 1024);
    map = new THREE.CanvasTexture(c); map.flipY = false;
  }
  return { geometry, map };
}

/** Поворот Земли: центр карты региона оказывается в нужной точке кадра, север — вверх. */
function earthQuaternion(): THREE.Quaternion {
  const { E, N, U } = basisAt(CENTER.lat, CENTER.lon);
  const L = new THREE.Matrix4().makeBasis(E, N, U);
  const d0 = MAP_TARGET.clone().sub(EARTH_C).normalize();
  const Nw = new THREE.Vector3(0, 1, 0).sub(d0.clone().multiplyScalar(d0.y)).normalize();
  const Ew = new THREE.Vector3().crossVectors(Nw, d0);
  const W = new THREE.Matrix4().makeBasis(Ew, Nw, d0);
  return new THREE.Quaternion().setFromRotationMatrix(W.multiply(L.clone().transpose()));
}

function Beacon({ id, ctl }: { id: BeaconId; ctl: OrbitCtl }) {
  const b = BEACONS.find((x) => x.id === id)!;
  const group = useRef<THREE.Group>(null);
  const ring = useRef<THREE.Mesh>(null);
  const ringMat = useRef<THREE.MeshBasicMaterial>(null);
  const quat = useMemo(
    () =>
      new THREE.Quaternion().setFromUnitVectors(
        new THREE.Vector3(0, 1, 0),
        llToVec(b.lat, b.lon, 1).normalize(),
      ),
    [b],
  );
  const pos = useMemo(() => llToVec(b.lat, b.lon, EARTH_R * 1.0012), [b]);

  useFrame(({ clock }) => {
    const g = group.current;
    if (!g) return;
    g.getWorldPosition(ctl.beacon[id]);
    const r = ring.current;
    if (r && ringMat.current) {
      const t = (clock.elapsedTime * 0.42) % 1;
      r.scale.setScalar(0.8 + t * 2.8);
      ringMat.current.opacity = 0.7 * (1 - t);
    }
  });

  return (
    <group position={pos} quaternion={quat}>
      <group ref={group} scale={1.15}>
        {/* Невидимая зона нажатия заметно больше самой метки: удобно мышью и пальцем */}
        <mesh
          rotation={[-Math.PI / 2, 0, 0]}
          position={[0, 0.02, 0]}
          onClick={(e) => {
            e.stopPropagation();
            ctl.onSelect?.();
          }}
          onPointerOver={() => {
            document.body.style.cursor = 'pointer';
            ctl.beaconHover = true;
          }}
          onPointerOut={() => {
            document.body.style.cursor = '';
            ctl.beaconHover = false;
          }}
        >
          <circleGeometry args={[0.55, 24]} />
          <meshBasicMaterial transparent opacity={0} depthWrite={false} />
        </mesh>
        <mesh rotation={[-Math.PI / 2, 0, 0]}>
          <circleGeometry args={[0.13, 24]} />
          <meshBasicMaterial color={P.alert} transparent opacity={0.95} />
        </mesh>
        <mesh ref={ring} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.01, 0]}>
          <ringGeometry args={[0.16, 0.2, 40]} />
          <meshBasicMaterial
            ref={ringMat}
            color={P.alert}
            transparent
            depthWrite={false}
            blending={THREE.NormalBlending}
          />
        </mesh>
        <mesh position={[0, 0.17, 0]}>
          <cylinderGeometry args={[0.012, 0.012, 0.34, 6]} />
          <meshBasicMaterial color="#ffffff" />
        </mesh>
        <mesh position={[0, 0.42, 0]}>
          <cylinderGeometry args={[0.1, 0.1, 0.2, 20]} />
          <meshStandardMaterial color="#fca5a5" metalness={0.7} roughness={0.3} />
        </mesh>
        <mesh position={[0, 0.521, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <circleGeometry args={[0.052, 20]} />
          <meshBasicMaterial color="#ffffff" />
        </mesh>
      </group>
    </group>
  );
}

export function Earth({ ctl, lite = false }: { ctl: OrbitCtl; lite?: boolean }) {
  const { gl } = useThree();
  // Choose once: automatic FPS changes must not suspend the scene or reload 8K assets.
  const gltf = useLoader(GLTFLoader, earthUrl);
  const [surface, clouds] = useLoader(THREE.TextureLoader, [surfaceUrl, cloudsUrl]);
  const { geometry: globe, map: color } = useMemo(() => prepareEarth(gltf, lite), [gltf, lite]);
  const quat = useMemo(earthQuaternion, []);
  const inverse = useMemo(() => quat.clone().invert(), [quat]);
  const group = useRef<THREE.Group>(null);
  const region = useMemo(makeRegionTexture, []);
  const uniforms = useMemo(
    () => ({
      uClouds: { value: clouds },
      uDrift: { value: 0 },
      uLocalSun: { value: LIGHT_DIR.clone().applyQuaternion(inverse) },
      uLocalCamera: { value: new THREE.Vector3() },
      uRadius: { value: EARTH_R },
      uSteps: { value: 6 },
    }),
    [clouds, inverse],
  );
  const material = useMemo(() => {
    color.colorSpace = THREE.SRGBColorSpace;
    surface.flipY = false; // UV модели в системе glTF (v от верхнего края), как у карты цвета
    for (const tex of [color, surface, clouds]) {
      tex.wrapS = THREE.RepeatWrapping;
      tex.anisotropy = Math.min(4, gl.capabilities.getMaxAnisotropy());
      tex.needsUpdate = true;
    }
    const m = new THREE.MeshStandardMaterial({
      map: color,
      bumpMap: surface,
      bumpScale: (EARTH_R * 6.4) / 6371,
      roughnessMap: surface,
      roughness: 1,
      metalness: 0,
      envMapIntensity: 0.08,
    });
    m.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, uniforms);
      shader.vertexShader = 'varying vec3 vGlobeLocal;\n' + shader.vertexShader;
      shader.vertexShader = shader.vertexShader.replace(
        '#include <begin_vertex>',
        '#include <begin_vertex>\nvGlobeLocal = position;',
      );
      shader.fragmentShader =
        `varying vec3 vGlobeLocal;
        uniform sampler2D uClouds; uniform float uDrift; uniform vec3 uLocalSun;\n` +
        shader.fragmentShader;
      shader.fragmentShader = shader.fragmentShader.replace(
        '#include <map_fragment>',
        `#include <map_fragment>
        vec3 groundN = normalize(vGlobeLocal);
        float incidence = max(0.16, dot(groundN, uLocalSun));
        vec3 projected = normalize(groundN + uLocalSun * 0.0022 / incidence);
        vec2 shadowUv = vec2(atan(projected.x, projected.z)/6.283185307+0.5+uDrift, asin(clamp(projected.y,-1.0,1.0))/3.141592654+0.5);
        float cloudShadow = smoothstep(0.28,0.94,texture2D(uClouds,shadowUv).r);
        diffuseColor.rgb *= exp(-cloudShadow * 0.95);
      `,
      );
    };
    m.customProgramCacheKey = () => 'earth-pbr-cloud-shadow-v1';
    return m;
  }, [color, surface, clouds, gl, uniforms]);
  useEffect(
    () => () => {
      region.dispose();
      material.dispose();
      globe.dispose();
    },
    [region, material, globe],
  );
  useFrame(({ clock, camera }) => {
    uniforms.uDrift.value = clock.elapsedTime * 0.000012;
    uniforms.uSteps.value = lite ? 2 : 4;
    if (group.current)
      group.current.worldToLocal(uniforms.uLocalCamera.value.copy(camera.position));
  });

  const patch = useMemo(() => {
    const SX = 48,
      SY = 28,
      pos: number[] = [],
      uv: number[] = [],
      idx: number[] = [];
    for (let j = 0; j <= SY; j++)
      for (let i = 0; i <= SX; i++) {
        const u = i / SX,
          v = j / SY;
        const lon = REGION.lonW + (REGION.lonE - REGION.lonW) * u,
          lat = REGION.latN - (REGION.latN - REGION.latS) * v;
        const p = llToVec(lat, lon, EARTH_R * 1.003);
        pos.push(p.x, p.y, p.z);
        uv.push(u, 1 - v);
      }
    for (let j = 0; j < SY; j++)
      for (let i = 0; i < SX; i++) {
        const a = j * (SX + 1) + i;
        idx.push(a, a + 1, a + SX + 1, a + 1, a + SX + 2, a + SX + 1);
      }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    g.setIndex(idx);
    return g;
  }, []);

  useEffect(() => () => patch.dispose(), [patch]);
  return (
    <group ref={group} position={EARTH_C} quaternion={quat}>
      <mesh geometry={globe} material={material} />
      <mesh geometry={patch} renderOrder={1}>
        <meshBasicMaterial
          map={region}
          opacity={0.9}
          transparent
          depthWrite={false}
          toneMapped={false}
          side={THREE.DoubleSide}
          polygonOffset
          polygonOffsetFactor={-2}
          polygonOffsetUnits={-2}
        />
      </mesh>
      <mesh scale={1.0028} renderOrder={2}>
        <sphereGeometry args={[EARTH_R, 64, 32]} />
        <shaderMaterial
          vertexShader={globeVertex}
          fragmentShader={cloudFragment}
          uniforms={uniforms}
          transparent
          depthWrite={false}
        />
      </mesh>
      <mesh scale={1.014} renderOrder={3}>
        <sphereGeometry args={[EARTH_R, 64, 32]} />
        <shaderMaterial
          vertexShader={globeVertex}
          fragmentShader={atmosphereFragment}
          uniforms={{
            uSun: { value: LIGHT_DIR },
            uCenter: { value: EARTH_C },
            uRadius: { value: EARTH_R },
          }}
          side={THREE.BackSide}
          transparent
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>
      {BEACONS.map((b) => (
        <Beacon key={b.id} id={b.id} ctl={ctl} />
      ))}
    </group>
  );
}
