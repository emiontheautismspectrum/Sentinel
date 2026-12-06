import * as THREE from 'three';
import { LIGHT_DIR } from './ctl';

/** One sun and a broad Earth bounce; black space carries no studio softboxes. */
export function makeEnvironment(gl: THREE.WebGLRenderer): THREE.WebGLRenderTarget {
  const scene = new THREE.Scene();
  const geometry = new THREE.SphereGeometry(50, 32, 16);
  const material = new THREE.ShaderMaterial({
    side: THREE.BackSide,
    uniforms: { uSun: { value: LIGHT_DIR } },
    vertexShader:
      'varying vec3 vD; void main(){ vD=position; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0); }',
    fragmentShader: `varying vec3 vD; uniform vec3 uSun;
      void main() {
        vec3 d=normalize(vD);
        float earth=smoothstep(0.15,0.8,dot(d,normalize(vec3(0.0,-1.0,-0.3))));
        vec3 col=vec3(0.003)+vec3(0.12,0.20,0.30)*earth;
        col+=vec3(18.0,17.2,15.8)*pow(max(dot(d,uSun),0.0),1800.0);
        gl_FragColor=vec4(col,1.0);
      }`,
  });
  scene.add(new THREE.Mesh(geometry, material));
  const pmrem = new THREE.PMREMGenerator(gl);
  const target = pmrem.fromScene(scene, 0, 0.1, 200);
  pmrem.dispose();
  geometry.dispose();
  material.dispose();
  return target;
}
