/** Local coordinates keep the geographic texture and the moving cloud shadows aligned. */
export const globeVertex = /* glsl */ `
varying vec3 vLocal;
varying vec3 vWorld;
void main() {
  vLocal = position;
  vWorld = (modelMatrix * vec4(position, 1.0)).xyz;
  gl_Position = projectionMatrix * viewMatrix * vec4(vWorld, 1.0);
}`;

export const cloudFragment = /* glsl */ `
uniform sampler2D uClouds;
uniform vec3 uLocalSun;
uniform vec3 uLocalCamera;
uniform float uDrift;
uniform float uRadius;
uniform float uSteps;
varying vec3 vLocal;
varying vec3 vWorld;
vec2 uvOf(vec3 p) {
  vec3 d = normalize(p);
  return vec2(atan(d.x, d.z) / 6.283185307 + 0.5 + uDrift, asin(clamp(d.y, -1.0, 1.0)) / 3.141592654 + 0.5);
}
float density(vec3 p) { return smoothstep(0.28, 0.94, texture2D(uClouds, uvOf(p)).r); }
void main() {
  vec3 n = normalize(vLocal);
  vec3 ray = normalize(vLocal - uLocalCamera);
  float mu = max(0.16, abs(dot(n, ray)));
  float stepLength = uRadius * 0.0014 / (mu * uSteps);
  vec3 p = vLocal;
  float transmittance = 1.0;
  vec3 light = vec3(0.0);
  float daylight = smoothstep(-0.06, 0.18, dot(n, uLocalSun));
  for (int i = 0; i < 6; i++) {
    if (float(i) >= uSteps) break;
    float h = (float(i) + 0.5) / uSteps;
    float rho = density(p) * sin(h * 3.141592654);
    float extinction = 1.0 - exp(-rho * 3.2 / (uSteps * sqrt(mu)));
    float occlusion = density(p + uLocalSun * uRadius * 0.003) * (1.0 - h);
    vec3 sunlight = vec3(1.0, 0.98, 0.94) * daylight * exp(-occlusion * 1.7);
    vec3 ambient = vec3(0.10, 0.15, 0.23) * (0.12 + daylight * 0.5);
    light += (sunlight + ambient) * extinction * transmittance;
    transmittance *= 1.0 - extinction;
    p += ray * stepLength;
  }
  float alpha = 1.0 - transmittance;
  if (alpha < 0.005) discard;
  gl_FragColor = vec4(light / max(alpha, 0.001), alpha);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;

/** Eight optical-depth samples through a spherical atmosphere, clipped at the ground. */
export const atmosphereFragment = /* glsl */ `
uniform vec3 uSun;
uniform vec3 uCenter;
uniform float uRadius;
varying vec3 vWorld;
varying vec3 vLocal;
vec2 sphereHit(vec3 o, vec3 d, float r) {
  float b = dot(o,d), q = b*b - dot(o,o) + r*r;
  if (q < 0.0) return vec2(1e5,-1e5);
  return vec2(-b-sqrt(q),-b+sqrt(q));
}
void main() {
  vec3 o = cameraPosition - uCenter;
  vec3 ray = normalize(vWorld-cameraPosition);
  vec2 outer = sphereHit(o,ray,uRadius*1.014);
  vec2 ground = sphereHit(o,ray,uRadius);
  float start = max(0.0,outer.x), finish = outer.y;
  if (ground.x > 0.0) finish = min(finish,ground.x);
  float stepSize = max(0.0,finish-start)/6.0;
  vec3 scattering = vec3(0.0);
  float opticalDepth = 0.0;
  float cosine = dot(ray,uSun);
  float phase = 0.75*(1.0+cosine*cosine);
  for (int i=0;i<6;i++) {
    vec3 p = o + ray*(start+(float(i)+0.5)*stepSize);
    float altitude = max(0.0,(length(p)-uRadius)/uRadius);
    float density = exp(-altitude/0.0015);
    float sunHeight = dot(normalize(p),uSun);
    float illuminated = smoothstep(-0.08,0.10,sunHeight);
    float amount = density*stepSize/uRadius*25.0;
    scattering += vec3(0.22,0.48,1.0)*amount*illuminated*exp(-opticalDepth)*phase;
    opticalDepth += amount;
  }
  gl_FragColor=vec4(scattering,1.0);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;
