import { useEffect, useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import { MOON_POS, SUN_POS, type OrbitCtl } from './ctl';
import { radialTexture, ringTexture, streakTexture } from './textures';

/* ───────── Звёзды ───────── */
const starVert = /* glsl */ `
attribute float aSize; attribute float aPhase; attribute float aTint;
uniform float uTime; uniform float uPx;
varying float vA; varying float vTint;
void main() {
  vA = 0.55 + 0.45 * sin(uTime * (0.6 + aSize * 0.5) + aPhase);
  vTint = aTint;
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  gl_PointSize = aSize * uPx;
  gl_Position = projectionMatrix * mv;
}`;
const starFrag = /* glsl */ `
varying float vA; varying float vTint;
void main() {
  vec2 d = gl_PointCoord - 0.5;
  float r = length(d);
  float a = smoothstep(0.5, 0.0, r);
  vec3 c = mix(vec3(1.0), vec3(0.55, 0.78, 1.0), vTint);
  gl_FragColor = vec4(c, a * vA);
}`;

export function Stars({ ctl, lite = false }: { ctl: OrbitCtl; lite?: boolean }) {
  const group = useRef<THREE.Group>(null);
  const mat = useRef<THREE.ShaderMaterial>(null);
  const geo = useMemo(() => {
    const N = lite ? 700 : 2200, pos = new Float32Array(N * 3), size = new Float32Array(N), ph = new Float32Array(N), tint = new Float32Array(N);
    for (let i = 0; i < N; i++) {
      const v = new THREE.Vector3().randomDirection().multiplyScalar(70 + Math.random() * 50);
      pos.set([v.x, Math.abs(v.y) * 0.8 - 6 + Math.random() * 4, -Math.abs(v.z) - 20], i * 3); // небо только впереди камеры
      size[i] = Math.random() < 0.04 ? 3.6 + Math.random() * 2 : 0.9 + Math.random() * 1.7;
      ph[i] = Math.random() * 6.28; tint[i] = Math.random() > 0.78 ? 1 : 0;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('aSize', new THREE.BufferAttribute(size, 1));
    g.setAttribute('aPhase', new THREE.BufferAttribute(ph, 1)); g.setAttribute('aTint', new THREE.BufferAttribute(tint, 1));
    return g;
  }, [lite]);
  useFrame(({ clock, gl }) => {
    if (mat.current) { mat.current.uniforms.uTime.value = clock.elapsedTime; mat.current.uniforms.uPx.value = gl.getPixelRatio(); }
    if (group.current) { group.current.rotation.y = ctl.pointer.x * 0.02; group.current.rotation.x = ctl.pointer.y * 0.012 - ctl.scroll * 0.05; }
  });
  return (
    <group ref={group}>
      <points geometry={geo} frustumCulled={false}>
        <shaderMaterial ref={mat} vertexShader={starVert} fragmentShader={starFrag} uniforms={{ uTime: { value: 0 }, uPx: { value: 1 } }} transparent depthWrite={false} blending={THREE.AdditiveBlending} />
      </points>
    </group>
  );
}

/* ───────── Солнце ───────── */
const sunVert = /* glsl */ `
varying vec3 vN; varying vec3 vP;
void main() { vN = normalize(normalMatrix * normal); vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
const sunFrag = /* glsl */ `
precision highp float;
varying vec3 vN; varying vec3 vP;
uniform float uTime; uniform float uBurst;
float hash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
float noise(vec3 x) { vec3 i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1,0,0)), f.x), mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x), mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z); }
float fbm(vec3 p) { float a = 0.5, s = 0.0; for (int i = 0; i < 3; i++) { s += a * noise(p); p *= 2.1; a *= 0.5; } return s; }
void main() {
  vec3 p = normalize(vP);
  float t = uTime * 0.06;
  float g = fbm(p * 5.0 + vec3(t, -t * 0.7, t * 0.5));
  float g2 = fbm(p * 11.0 - vec3(t * 1.6));
  float plasma = g * 0.7 + g2 * 0.3;
  float facing = clamp(dot(normalize(vN), vec3(0.0, 0.0, 1.0)), 0.0, 1.0);
  float limb = pow(facing, 0.45);
  vec3 hot = vec3(1.0, 0.96, 0.82), mid = vec3(1.0, 0.72, 0.28), cool = vec3(0.95, 0.38, 0.08);
  vec3 col = mix(cool, mid, smoothstep(0.35, 0.6, plasma));
  col = mix(col, hot, smoothstep(0.55, 0.8, plasma) * 0.8);
  col *= (0.55 + 0.65 * limb);
  gl_FragColor = vec4(col * (2.2 + uBurst * 1.6), 1.0);
}`;

const coronaFrag = /* glsl */ `
varying vec2 vUv;
uniform float uTime; uniform float uBurst;
float hash(float n) { return fract(sin(n) * 43758.5453); }
float noise(float x) { float i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f); return mix(hash(i), hash(i + 1.0), f); }
void main() {
  vec2 d = vUv - 0.5; float r = length(d) * 2.0; float ang = atan(d.y, d.x);
  float halo = exp(-r * 3.2) * 1.1 + exp(-r * 9.0) * 0.9;
  float rays = pow(noise(ang * 5.0 + uTime * 0.15) * 0.65 + noise(ang * 13.0 - uTime * 0.2) * 0.35, 2.4);
  float spikes = rays * exp(-r * 2.4) * (0.7 + uBurst * 1.4);
  float edge = smoothstep(1.0, 0.55, r);
  vec3 c = vec3(1.0, 0.62, 0.24) * (halo + spikes) * edge;
  gl_FragColor = vec4(c, (halo + spikes) * edge);
}`;

export function Sun({ ctl }: { ctl: OrbitCtl }) {
  const body = useRef<THREE.ShaderMaterial>(null);
  const corona = useRef<THREE.ShaderMaterial>(null);
  const coronaMesh = useRef<THREE.Mesh>(null);
  const flares = useRef<THREE.Group>(null);
  const burst = useRef({ v: 0, next: 4 });
  const tex = useMemo(() => ({ glow: radialTexture([[0, 'rgba(255,230,180,0.9)'], [0.25, 'rgba(255,170,80,0.35)'], [1, 'rgba(255,120,40,0)']]), ring: ringTexture(), streak: streakTexture(), orb: radialTexture([[0, 'rgba(255,255,255,0.5)'], [0.5, 'rgba(160,200,255,0.18)'], [1, 'rgba(120,170,255,0)']]) }), []);
  useEffect(() => () => Object.values(tex).forEach((t) => t.dispose()), [tex]);
  const ghosts = useMemo(() => [
    { t: 0.34, s: 0.42, map: 'ring' as const, o: 0.16 }, { t: 0.55, s: 0.3, map: 'orb' as const, o: 0.22 },
    { t: 0.78, s: 0.5, map: 'orb' as const, o: 0.14 },
  ], []);

  useFrame(({ clock, camera }, dt) => {
    const t = clock.elapsedTime, b = burst.current;
    if (t > b.next) { b.v = 1; b.next = t + 5 + Math.random() * 5; } // редкая яркая вспышка короны, как в референсе
    b.v = Math.max(0, b.v - dt * 0.6);
    const k = Math.sin(Math.min(1, b.v) * Math.PI);
    if (body.current) { body.current.uniforms.uTime.value = t; body.current.uniforms.uBurst.value = k; }
    if (corona.current) { corona.current.uniforms.uTime.value = t; corona.current.uniforms.uBurst.value = k; }
    coronaMesh.current?.quaternion.copy(camera.quaternion);
    const g = flares.current;
    if (g) { g.children.forEach((c) => c.quaternion.copy(camera.quaternion)); const fade = 1 - ctl.scroll * 0.9; g.visible = fade > 0.05; }
  });

  return (
    <group position={SUN_POS}>
      <mesh><sphereGeometry args={[1.45, 32, 32]} /><shaderMaterial ref={body} vertexShader={sunVert} fragmentShader={sunFrag} uniforms={{ uTime: { value: 0 }, uBurst: { value: 0 } }} toneMapped={false} /></mesh>
      <mesh ref={coronaMesh} scale={11}><planeGeometry args={[1, 1]} /><shaderMaterial ref={corona} vertexShader="varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }" fragmentShader={coronaFrag} uniforms={{ uTime: { value: 0 }, uBurst: { value: 0 } }} transparent depthWrite={false} blending={THREE.AdditiveBlending} /></mesh>
      <group ref={flares}>
        <mesh scale={[16, 1.1, 1]}><planeGeometry args={[1, 1]} /><meshBasicMaterial map={tex.streak} transparent depthWrite={false} blending={THREE.AdditiveBlending} opacity={0.4} toneMapped={false} /></mesh>
        {ghosts.map((g, i) => {
          const p = new THREE.Vector3(0, 0.2, 0).sub(SUN_POS).multiplyScalar(g.t);
          return <mesh key={i} position={p} scale={g.s * 2.2}><planeGeometry args={[1, 1]} /><meshBasicMaterial map={tex[g.map]} transparent depthWrite={false} depthTest={false} blending={THREE.AdditiveBlending} opacity={g.o} toneMapped={false} /></mesh>;
        })}
      </group>
    </group>
  );
}

/* ───────── Луна ───────── */
const moonVert = /* glsl */ `
varying vec3 vN; varying vec3 vP;
void main() { vN = normalize(mat3(modelMatrix) * normal); vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;

const moonFrag = /* glsl */ `
precision highp float;
varying vec3 vN; varying vec3 vP;
uniform vec3 uLight;
float hash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
float noise(vec3 x) { vec3 i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1,0,0)), f.x), mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x), mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z); }
float fbm(vec3 p) { float a = 0.5, s = 0.0; for (int i = 0; i < 5; i++) { s += a * noise(p); p *= 2.0; a *= 0.5; } return s; }
float crater(vec3 p, float scale) {
  vec3 q = p * scale; vec3 i = floor(q), f = fract(q); float d = 1.0; float rim = 0.0;
  for (int x = -1; x <= 1; x++) for (int y = -1; y <= 1; y++) for (int z = -1; z <= 1; z++) {
    vec3 g = vec3(float(x), float(y), float(z)); vec3 o = vec3(hash(i + g), hash(i + g + 7.1), hash(i + g + 13.3));
    float dist = length(g + o - f); d = min(d, dist);
  }
  return d;
}
void main() {
  vec3 p = normalize(vP);
  float maria = smoothstep(0.48, 0.62, fbm(p * 2.2 + 3.0));
  float c1 = crater(p, 5.0), c2 = crater(p, 11.0);
  float bowl = smoothstep(0.28, 0.0, c1) * 0.5 + smoothstep(0.24, 0.0, c2) * 0.35;
  float rimline = smoothstep(0.30, 0.26, c1) - smoothstep(0.26, 0.22, c1);
  vec3 base = mix(vec3(0.62, 0.63, 0.66), vec3(0.33, 0.34, 0.38), maria);
  base *= 1.0 - bowl * 0.45; base += rimline * 0.1;
  float lam = clamp(dot(normalize(vN), normalize(uLight)), 0.0, 1.0);
  float lit = smoothstep(0.0, 0.5, lam);
  vec3 col = base * (0.04 + lit * 1.15);
  col += vec3(0.04, 0.07, 0.12) * (1.0 - lit) * 0.5;
  gl_FragColor = vec4(col, 1.0);
}`;

export function Moon() {
  const ref = useRef<THREE.Mesh>(null);
  const light = useMemo(() => SUN_POS.clone().sub(MOON_POS).normalize(), []);
  useFrame((_, dt) => { if (ref.current) ref.current.rotation.y += dt * 0.02; });
  return (
    <mesh ref={ref} position={MOON_POS} rotation={[0.2, 0.4, 0]}>
      <sphereGeometry args={[0.8, 32, 32]} />
      <shaderMaterial vertexShader={moonVert} fragmentShader={moonFrag} uniforms={{ uLight: { value: light } }} />
    </mesh>
  );
}
