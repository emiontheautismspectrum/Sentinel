import { P } from '@/shared/lib/palette';
import { useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import type { OrbitCtl } from './ctl';

const vert = /* glsl */ `
varying vec2 vUv; varying vec3 vN; varying vec3 vWP;
void main() { vUv = uv; vN = normalize(mat3(modelMatrix) * normal); vec4 wp = modelMatrix * vec4(position, 1.0); vWP = wp.xyz; gl_Position = projectionMatrix * viewMatrix * wp; }`;
const frag = /* glsl */ `
varying vec2 vUv; varying vec3 vN; varying vec3 vWP;
uniform float uTime; uniform float uPulse; uniform vec3 uColor;
void main() {
  float y = vUv.y; // 0 — цель, 1 — спутник
  vec3 view = normalize(cameraPosition - vWP);
  float soft = pow(abs(dot(normalize(vN), view)), 1.3);
  float body = mix(0.55, 0.05, y);
  float scan = smoothstep(0.55, 1.0, sin((y * 16.0 - uTime * 2.6) * 1.0)) * 0.45;
  float head = exp(-pow((y - (1.0 - fract(uTime * 0.55))) * 9.0, 2.0)) * 0.9;
  float a = (body + scan * (1.0 - y) + head) * soft * (1.0 + uPulse * 1.8);
  gl_FragColor = vec4(uColor * a * 1.3, a);
}`;

/** Луч связи: от сенсора спутника к активному маяку; при смене сектора плавно переводится. */
export function Beam({ ctl }: { ctl: OrbitCtl }) {
  const cone = useRef<THREE.Mesh>(null);
  const core = useRef<THREE.Mesh>(null);
  const mat = useRef<THREE.ShaderMaterial>(null);
  const aim = useRef(new THREE.Vector3());
  const init = useRef(false);
  const up = useMemo(() => new THREE.Vector3(0, 1, 0), []);
  const dir = useMemo(() => new THREE.Vector3(), []);
  const mid = useMemo(() => new THREE.Vector3(), []);
  const coolColor = useMemo(() => new THREE.Color(P.accent), []);
  const hotColor = useMemo(() => new THREE.Color(P.accent), []);

  useFrame(({ clock }, dt) => {
    const target = ctl.beacon[ctl.active];
    if (!init.current && target.lengthSq() > 0) { aim.current.copy(target); init.current = true; }
    aim.current.lerp(target, Math.min(1, dt * 5));
    const from = ctl.satWorld;
    dir.subVectors(from, aim.current);
    const len = dir.length();
    if (len < 0.01) return;
    dir.normalize();
    mid.addVectors(from, aim.current).multiplyScalar(0.5);
    for (const m of [cone.current, core.current]) { if (!m) continue; m.position.copy(mid); m.quaternion.setFromUnitVectors(up, dir); m.scale.set(1, len, 1); }
    if (mat.current) {
      mat.current.uniforms.uTime.value = clock.elapsedTime;
      mat.current.uniforms.uPulse.value = ctl.scanPulse;
      (mat.current.uniforms.uColor.value as THREE.Color).copy(coolColor).lerp(hotColor, ctl.active === 'tashkent' ? 0.55 : 0);
    }
  });

  return (
    <>
      <mesh ref={cone} frustumCulled={false}>
        <cylinderGeometry args={[0.03, 0.62, 1, 40, 1, true]} />
        <shaderMaterial ref={mat} vertexShader={vert} fragmentShader={frag} uniforms={{ uTime: { value: 0 }, uPulse: { value: 0 }, uColor: { value: new THREE.Color(P.accent) } }} transparent depthWrite={false} blending={THREE.NormalBlending} side={THREE.DoubleSide} />
      </mesh>
      <mesh ref={core} frustumCulled={false}>
        <cylinderGeometry args={[0.006, 0.014, 1, 6, 1, true]} />
        <meshBasicMaterial color={P.alert} transparent opacity={0.7} depthWrite={false} blending={THREE.NormalBlending} toneMapped={false} />
      </mesh>
    </>
  );
}
