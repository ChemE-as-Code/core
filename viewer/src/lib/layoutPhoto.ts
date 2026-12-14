/**
 * The realistic look of the layout view (`look=realistic`; "photo" in the code): the studio
 * look's materials under an outdoor daylight
 * setting, meant to read as a photograph of the plant rather than as a model.
 *
 * - A physical sky (three's Preetham `Sky` with clouds) as the background, its sun the scene's
 *   sun, and the environment light pre-filtered from the same sky over a ground of the
 *   landscape's colour, so reflections and skylight match what is seen.
 * - Procedural surface detail in the shaders, by material hint ({@link PHOTO_GRAIN}, as uniforms of
 *   one shared program): 3D noise in
 *   world space (no texture coordinates, so it does not stretch along a long pipe) varies the
 *   colour and the roughness and bumps the normal (paint orange peel, dented cladding, cast
 *   concrete), with grime near the ground and dust on surfaces that face up. The noise fades by
 *   the pixel's footprint, so it does not sparkle from afar.
 * - A gravel site ground in a landscape that fades into the haze at the horizon, aerial
 *   perspective (exponential fog in the sky's horizon colour).
 * - Post: ambient occlusion (GTAO), a faint bloom of the sun's highlights, ACES filmic tone mapping, and a
 *   lens finish (vignette, a little grain and chromatic aberration at the edges).
 *
 * The sky is y-up (three's convention) and the site is z-up: the background and the environment are
 * turned by {@link SKY_ROTATION}.
 */
import * as THREE from "three";
import { Sky } from "three/examples/jsm/objects/Sky.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { ShaderPass } from "three/examples/jsm/postprocessing/ShaderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { ambientOcclusion, type Realism } from "./layoutRealism";

/** Direction to the sun in the site frame (x east, y north, z up): south-west, 35° high. */
export const PHOTO_SUN = new THREE.Vector3(-0.55, -0.72, 0.62).normalize();

/** Turns the y-up sky into the z-up site (the sky's up is the site's z). */
export const SKY_ROTATION = new THREE.Euler(Math.PI / 2, 0, 0);

/** A site direction in the sky's frame (the inverse of {@link SKY_ROTATION}). */
export function siteToSky(v: THREE.Vector3): THREE.Vector3 {
  return new THREE.Vector3(v.x, v.z, -v.y);
}

/**
 * Procedural surface detail of a material hint. `scale`: cycles per metre of the finest noise;
 * `bump`: its height (m); `rough`: roughness variation (±); `tint`: colour variation (±, a
 * fraction); `dirt`: grime within a metre or so of the ground (0 to 1); `dust`: dust on
 * upward-facing surfaces (0 to 1).
 */
export interface Grain {
  scale: number;
  bump: number;
  rough: number;
  tint: number;
  dirt: number;
  dust: number;
}

const BASE: Grain = { scale: 8, bump: 0.0004, rough: 0.12, tint: 0.06, dirt: 0.35, dust: 0.18 };
const METAL_SHEET: Grain = { scale: 3, bump: 0.0012, rough: 0.12, tint: 0.05, dirt: 0.3, dust: 0.2 };
const PAINT: Grain = { scale: 14, bump: 0.00025, rough: 0.1, tint: 0.05, dirt: 0.35, dust: 0.22 };
const MASONRY: Grain = { scale: 4, bump: 0.0015, rough: 0.06, tint: 0.12, dirt: 0.5, dust: 0 };

/** Surface detail by material hint; a hint not listed gets the base grain, `null` none. */
export const PHOTO_GRAIN: Record<string, Grain | null> = {
  shell: PAINT,
  painted: PAINT,
  casing: PAINT,
  motor: { ...PAINT, dirt: 0.45 },
  plates: PAINT,
  fan: { ...PAINT, dust: 0.1 },
  steel: { ...PAINT, scale: 10, tint: 0.08, dirt: 0.45, dust: 0.3 },
  stair: { ...PAINT, scale: 10, tint: 0.08, dirt: 0.5, dust: 0.3 },
  handrail: PAINT,
  guard: PAINT,
  cage: PAINT,
  crane: PAINT,
  pipe: { ...PAINT, scale: 12, dust: 0.3 },
  nozzle: PAINT,
  inline: PAINT,
  valve: { ...PAINT, dirt: 0.45 },
  handwheel: PAINT,
  actuator: PAINT,
  instrument: PAINT,
  flange: { ...PAINT, rough: 0.14 },
  // Aluminium jacketing: large shallow dents and overlaps catch the light.
  insulation: METAL_SHEET,
  insulation_jacket: METAL_SHEET,
  insulation_personnel: { ...METAL_SHEET, rough: 0.16 },
  cladding: METAL_SHEET,
  roof: METAL_SHEET,
  louvre: METAL_SHEET,
  tray_power: { ...METAL_SHEET, scale: 9, tint: 0.12 },
  tray_instrument: { ...METAL_SHEET, scale: 9, tint: 0.12 },
  duct_supply: METAL_SHEET,
  duct_extract: METAL_SHEET,
  duct_outdoor: METAL_SHEET,
  duct_exhaust: METAL_SHEET,
  // Hot-dip galvanising: spangle (strong, fine colour and roughness variation).
  galvanised: { scale: 9, bump: 0.0002, rough: 0.22, tint: 0.16, dirt: 0.35, dust: 0.2 },
  grating: { scale: 6, bump: 0, rough: 0.16, tint: 0.12, dirt: 0.45, dust: 0.15 },
  stainless: { scale: 30, bump: 0.00004, rough: 0.1, tint: 0.03, dirt: 0.15, dust: 0.05 },
  concrete: { scale: 3, bump: 0.003, rough: 0.05, tint: 0.18, dirt: 0.5, dust: 0 },
  fire_wall: MASONRY,
  wall: MASONRY,
  building: MASONRY,
  building_modelled: MASONRY,
  building_open: MASONRY,
  road: { scale: 5, bump: 0.002, rough: 0.05, tint: 0.2, dirt: 0, dust: 0 },
  asphalt: { scale: 6, bump: 0.002, rough: 0.05, tint: 0.16, dirt: 0, dust: 0 },
  ballast: { scale: 9, bump: 0.006, rough: 0.05, tint: 0.3, dirt: 0, dust: 0 },
  area: { scale: 2, bump: 0.002, rough: 0.05, tint: 0.2, dirt: 0, dust: 0 },
  glass: null,
  zone: null,
  envelope: null,
};

export function photoGrain(material: string): Grain | null {
  return material in PHOTO_GRAIN ? PHOTO_GRAIN[material]! : BASE;
}

/** The gravel and compacted ground of the site. */
export const SITE_GROUND: Grain = { scale: 3, bump: 0.004, rough: 0.04, tint: 0.22, dirt: 0, dust: 0 };
const SITE_GROUND_COLOR = "#8e8a80";
/** The land around the site: grass, and further out fields ({@link FIELDS}). */
const LAND: Grain = { scale: 1.5, bump: 0.006, rough: 0.04, tint: 0.12, dirt: 0, dust: 0 };
const LAND_COLOR = "#77824f";
/**
 * Fields beyond the trees around the site: a grid of plots (m) in a few crop colours (sRGB), each
 * with rows in its own direction, from `start` m beyond the site's edge.
 */
export const FIELDS = { plot: [110, 75] as const, start: 85, colors: ["#a69a62", "#7f8b4c", "#8d7a57", "#6b7f45", "#b3a66f"] };

/** Value noise and its octaves in world space, shared by every patched material. */
const NOISE = /* glsl */ `
varying vec3 vPhotoWorld;
varying vec3 vPhotoNormal;
float photoHash(vec3 p) {
  p = fract(p * 0.3183099 + vec3(0.71, 0.113, 0.419));
  p *= 17.0;
  return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}
float photoNoise(vec3 x) {
  vec3 i = floor(x);
  vec3 g = fract(x);
  vec3 u = g * g * g * (g * (g * 6.0 - 15.0) + 10.0);
  return mix(
    mix(mix(photoHash(i), photoHash(i + vec3(1, 0, 0)), u.x), mix(photoHash(i + vec3(0, 1, 0)), photoHash(i + vec3(1, 1, 0)), u.x), u.y),
    mix(mix(photoHash(i + vec3(0, 0, 1)), photoHash(i + vec3(1, 0, 1)), u.x), mix(photoHash(i + vec3(0, 1, 1)), photoHash(i + vec3(1, 1, 1)), u.x), u.y),
    u.z);
}
// Octaves from the base frequency up, each faded out once a pixel covers most of its cycle; the
// result stays centred on 0.5.
float photoFbm(vec3 p, float freq, float footprint) {
  float sum = 0.0;
  float amp = 0.5;
  for (int i = 0; i < 4; i++) {
    float w = 1.0 - smoothstep(0.25, 0.7, footprint * freq);
    sum += amp * w * (photoNoise(p * freq) - 0.5);
    freq *= 2.03;
    amp *= 0.5;
    p = p.yzx + vec3(3.1, 1.7, 5.3);
  }
  return 0.5 + sum;
}
// Bump mapping from a height's screen derivatives (Mikkelsen), with unnormalised surface
// derivatives so a height in metres gives the true slope.
vec3 photoPerturb(vec3 pos, vec3 n, vec2 dHdxy, float faceDir) {
  vec3 sx = dFdx(pos);
  vec3 sy = dFdy(pos);
  vec3 r1 = cross(sy, n);
  vec3 r2 = cross(n, sx);
  float det = dot(sx, r1) * faceDir;
  vec3 grad = sign(det) * (dHdxy.x * r1 + dHdxy.y * r2);
  return normalize(abs(det) * n - grad);
}
`;

/** The uniforms of a grain: its parameters and the local origin of its noise. */
export interface GrainUniforms {
  [name: string]: THREE.IUniform;
  /** scale, bump, rough, tint. */
  photoGrainA: THREE.IUniform<THREE.Vector4>;
  /** dirt, dust. */
  photoGrainB: THREE.IUniform<THREE.Vector2>;
  photoOrigin: THREE.IUniform<THREE.Vector3>;
}

export function grainUniforms(grain: Grain, origin: THREE.Vector3 = new THREE.Vector3()): GrainUniforms {
  const u: GrainUniforms = {
    photoGrainA: { value: new THREE.Vector4() },
    photoGrainB: { value: new THREE.Vector2() },
    photoOrigin: { value: new THREE.Vector3() },
  };
  return setGrainUniforms(u, grain, origin);
}

function setGrainUniforms(u: GrainUniforms, grain: Grain, origin: THREE.Vector3): GrainUniforms {
  u.photoGrainA.value.set(grain.scale, grain.bump, grain.rough, grain.tint);
  u.photoGrainB.value.set(grain.dirt, grain.dust);
  // The noise is sampled about a local origin, so large site coordinates keep its precision.
  u.photoOrigin.value.set(origin.x, origin.y, 0);
  return u;
}

/**
 * The shader patch of the grain (for `material.onBeforeCompile`). The grain's parameters are
 * uniforms, so every grain shares one program per material variant: the look compiles a handful
 * of programs, not one per material hint.
 */
export function grainShader(uniforms: GrainUniforms): (shader: THREE.WebGLProgramParametersWithUniforms) => void {
  return (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vPhotoWorld;\nvarying vec3 vPhotoNormal;")
      .replace(
        "#include <worldpos_vertex>",
        `#include <worldpos_vertex>
{
  vec4 photoPos = vec4(transformed, 1.0);
#ifdef USE_INSTANCING
  photoPos = instanceMatrix * photoPos;
#endif
  vPhotoWorld = (modelMatrix * photoPos).xyz;
  vPhotoNormal = normalize((vec4(transformedNormal, 0.0) * viewMatrix).xyz);
}`,
      );
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>\nuniform vec4 photoGrainA;\nuniform vec2 photoGrainB;\nuniform vec3 photoOrigin;\n${NOISE}`)
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
vec3 photoLocal = vPhotoWorld - photoOrigin;
float photoFoot = length(fwidth(vPhotoWorld));
float photoFine = photoFbm(photoLocal, photoGrainA.x, photoFoot);
float photoBlot = photoNoise(photoLocal * photoGrainA.x * 0.11 + 7.0);
diffuseColor.rgb *= 1.0 + photoGrainA.w * ((photoBlot - 0.5) * 2.0 + (photoFine - 0.5));
float photoGrime = photoGrainB.x * (1.0 - smoothstep(0.0, 1.4, vPhotoWorld.z)) * (0.55 + 0.9 * photoBlot);
diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * vec3(0.52, 0.47, 0.41), clamp(photoGrime, 0.0, 1.0));
float photoDust = photoGrainB.y * smoothstep(0.75, 0.98, vPhotoNormal.z) * smoothstep(0.3, 0.8, photoBlot);
diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.55, 0.52, 0.47), clamp(photoDust, 0.0, 1.0));`,
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
roughnessFactor = clamp(roughnessFactor + photoGrainA.z * ((photoFine - 0.5) * 2.0 + (photoBlot - 0.5)) + 0.35 * photoGrime + 0.4 * photoDust, 0.04, 1.0);`,
      )
      .replace(
        "#include <normal_fragment_maps>",
        // The bump's height is the colour's noise (no second evaluation); no bump leaves the normal.
        `#include <normal_fragment_maps>
if (photoGrainA.y > 0.0) {
  float photoH = photoGrainA.y * photoFine;
  normal = photoPerturb(-vViewPosition, normal, vec2(dFdx(photoH), dFdy(photoH)), faceDirection);
}`,
      );
  };
}

/** The program key of every grain-patched material. */
export const GRAIN_PROGRAM = "photo-grain";

/** Grain uniforms by material: outside `userData`, which exports would copy into glTF extras. */
const grainState = new WeakMap<THREE.Material, GrainUniforms>();

/** Give a material a grain (its noise about `origin`), or take it away (`null`). */
export function setGrain(material: THREE.Material, grain: Grain | null, origin: THREE.Vector3 = new THREE.Vector3()): void {
  const current = grainState.get(material);
  if (!grain) {
    if (!current) return;
    grainState.delete(material);
    material.onBeforeCompile = () => {};
    material.customProgramCacheKey = () => "";
    material.needsUpdate = true;
    return;
  }
  if (current) {
    // Only the uniforms change: no recompile.
    setGrainUniforms(current, grain, origin);
    return;
  }
  const uniforms = grainUniforms(grain, origin);
  grainState.set(material, uniforms);
  material.onBeforeCompile = grainShader(uniforms);
  material.customProgramCacheKey = () => GRAIN_PROGRAM;
  material.needsUpdate = true;
}

/** The lens finish after tone mapping: vignette, grain and chromatic aberration at the edges. */
const FinishShader = {
  name: "PhotoFinishShader",
  uniforms: {
    tDiffuse: { value: null as THREE.Texture | null },
    resolution: { value: new THREE.Vector2(1, 1) },
    vignette: { value: 0.28 },
    grain: { value: 0.012 },
    seed: { value: 0 },
    aberration: { value: 0.12 },
  },
  vertexShader: /* glsl */ `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`,
  fragmentShader: /* glsl */ `
uniform sampler2D tDiffuse;
uniform vec2 resolution;
uniform float vignette;
uniform float grain;
uniform float seed;
uniform float aberration;
varying vec2 vUv;
float rand(vec2 co) { return fract(sin(dot(co, vec2(12.9898, 78.233))) * 43758.5453); }
void main() {
  vec2 c = vUv - 0.5;
  float r2 = dot(c, c);
  vec2 shift = c * r2 * aberration / resolution * 40.0;
  vec4 base = texture2D(tDiffuse, vUv);
  vec3 col = vec3(texture2D(tDiffuse, vUv + shift).r, base.g, texture2D(tDiffuse, vUv - shift).b);
  col *= 1.0 - vignette * smoothstep(0.08, 0.6, r2 * 1.6);
  col += grain * (rand(vUv * resolution + seed) - 0.5);
  gl_FragColor = vec4(col, base.a);
}`,
};

export interface PhotoOptions {
  /** The site ground plane (its material is swapped while the look is on). */
  ground: THREE.Mesh;
  /** Where the land around the site is centred, its size (m) and the site's rectangle. */
  centre: THREE.Vector3;
  span: number;
}

export interface Photo extends Realism {
  /** Sky background (a cube map, to be shown with {@link SKY_ROTATION}). */
  background: THREE.Texture;
  /** The sky's colour at the horizon (linear), for the haze. */
  horizon: THREE.Color;
  /** Put the look's objects and settings into the scene, or take them out. */
  enable(on: boolean): void;
}

/** The sky, its environment, the land and the composer of the realistic look (made on first use). */
export function createPhoto(renderer: THREE.WebGLRenderer, scene: THREE.Scene, camera: THREE.Camera, width: number, height: number, options: PhotoOptions): Photo {
  // The sky, rendered once into a cube map for the background, and below the horizon its haze.
  const sky = new Sky();
  sky.scale.setScalar(50);
  const u = sky.material.uniforms;
  u.turbidity!.value = 5;
  u.rayleigh!.value = 1.6;
  u.mieCoefficient!.value = 0.004;
  u.mieDirectionalG!.value = 0.8;
  u.cloudCoverage!.value = 0.32;
  u.cloudDensity!.value = 0.45;
  u.cloudScale!.value = 0.00025;
  u.time!.value = 120;
  u.sunPosition!.value.copy(siteToSky(PHOTO_SUN));
  const skyScene = new THREE.Scene();
  skyScene.add(sky);
  // The sun disc is dimmed in the background (the bloom would flare it), and left out of the
  // environment light: the directional light is the sun, with its shadows.
  u.showSunDisc!.value = 0.002;
  const cubeTarget = new THREE.WebGLCubeRenderTarget(1024, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter });
  new THREE.CubeCamera(0.1, 100, cubeTarget).update(renderer, skyScene);
  u.showSunDisc!.value = 0;

  // The horizon colour: the sky just above the horizon on the four side faces, averaged, read
  // from a small float cube (float is readable everywhere, half float not).
  const horizon = new THREE.Color(0, 0, 0);
  const probe = new THREE.WebGLCubeRenderTarget(16, { type: THREE.FloatType });
  new THREE.CubeCamera(0.1, 100, probe).update(renderer, skyScene);
  const pixel = new Float32Array(4);
  for (const face of [0, 1, 4, 5]) {
    pixel.fill(0);
    renderer.readRenderTargetPixels(probe, 8, 8, 1, 1, pixel, face);
    horizon.r += pixel[0]! / 4;
    horizon.g += pixel[1]! / 4;
    horizon.b += pixel[2]! / 4;
  }
  probe.dispose();
  if (!(horizon.r + horizon.g + horizon.b > 0)) horizon.setRGB(0.55, 0.62, 0.72);

  // The environment light: the same sky over a ground of the land's colour (lit by it).
  const land = new THREE.Color(LAND_COLOR);
  const envGround = new THREE.Mesh(new THREE.CircleGeometry(80, 48), new THREE.MeshBasicMaterial({ color: land.clone().multiplyScalar(0.9), side: THREE.DoubleSide }));
  envGround.rotation.x = -Math.PI / 2;
  envGround.position.y = -1;
  skyScene.add(envGround);
  const pmrem = new THREE.PMREMGenerator(renderer);
  const envTarget = pmrem.fromScene(skyScene, 0, 0.1, 100);
  const environment = envTarget.texture;
  pmrem.dispose();
  envGround.geometry.dispose();
  envGround.material.dispose();
  sky.geometry.dispose();
  sky.material.dispose();

  // The site ground and the land around it out to the haze (a frame around the site, so the two
  // never fight for depth).
  const siteGround = new THREE.MeshStandardMaterial({ color: SITE_GROUND_COLOR, roughness: 0.95, metalness: 0 });
  setGrain(siteGround, SITE_GROUND, options.centre);
  const groundBox = new THREE.Box3().setFromObject(options.ground);
  // Inside the cameras' far plane (12 spans), corners and an orbiting camera included.
  const reach = options.span * 5;
  const landGeometry = frame(groundBox, options.centre, reach);
  const landMaterial = new THREE.MeshStandardMaterial({ color: LAND_COLOR, roughness: 0.97, metalness: 0 });
  // The land fades into the horizon's haze towards its edge.
  const fadeGrain = grainShader(grainUniforms(LAND, options.centre));
  landMaterial.onBeforeCompile = (shader) => {
    fadeGrain(shader);
    shader.uniforms.photoCentre = { value: options.centre };
    shader.uniforms.photoHorizon = { value: horizon };
    shader.uniforms.photoReach = { value: reach };
    shader.uniforms.photoSite = { value: new THREE.Vector4(groundBox.min.x, groundBox.min.y, groundBox.max.x, groundBox.max.y) };
    shader.uniforms.photoFields = { value: FIELDS.colors.map((c) => new THREE.Color(c)) };
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>\nuniform vec3 photoCentre;\nuniform vec3 photoHorizon;\nuniform float photoReach;\nuniform vec4 photoSite;\nuniform vec3 photoFields[${FIELDS.colors.length}];`)
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
{
  // Fields: the plot's colour and its rows, from a little beyond the trees around the site.
  vec2 fieldAt = vPhotoWorld.xy - photoSite.xy;
  // Each row of plots shifted by its own amount, so the fields do not line up as a chequerboard.
  fieldAt.x += fract(sin(floor(fieldAt.y / ${FIELDS.plot[1]}.0) * 91.7) * 4375.85) * ${FIELDS.plot[0]}.0;
  vec2 plot = floor(fieldAt / vec2(${FIELDS.plot[0]}.0, ${FIELDS.plot[1]}.0));
  float pick = fract(sin(dot(plot, vec2(12.9898, 78.233))) * 43758.5453);
  vec3 crop = photoFields[0];
  for (int i = 1; i < ${FIELDS.colors.length}; i++) if (pick * ${FIELDS.colors.length}.0 >= float(i)) crop = photoFields[i];
  float turn = fract(pick * 7.13) * 3.1416;
  float rows = 0.5 + 0.5 * sin(dot(fieldAt, vec2(cos(turn), sin(turn))) * 2.4);
  // A dark seam of hedge or track between plots.
  vec2 inPlot = fract(fieldAt / vec2(${FIELDS.plot[0]}.0, ${FIELDS.plot[1]}.0)) * vec2(${FIELDS.plot[0]}.0, ${FIELDS.plot[1]}.0);
  float seam = 1.0 - smoothstep(0.0, 2.5, min(min(inPlot.x, inPlot.y), min(${FIELDS.plot[0]}.0 - inPlot.x, ${FIELDS.plot[1]}.0 - inPlot.y)));
  vec2 out2 = max(photoSite.xy - vPhotoWorld.xy, vPhotoWorld.xy - photoSite.zw);
  float beyond = max(out2.x, out2.y);
  float field = smoothstep(${FIELDS.start}.0, ${FIELDS.start + 40}.0, beyond);
  vec3 fieldColor = crop * (0.88 + 0.12 * rows) * (0.92 + 0.16 * photoBlot);
  fieldColor = mix(fieldColor, fieldColor * vec3(0.55, 0.62, 0.45), seam * 0.8);
  diffuseColor.rgb = mix(diffuseColor.rgb, fieldColor, field);
}`,
      )
      .replace(
        "#include <fog_fragment>",
        `#include <fog_fragment>
gl_FragColor.rgb = mix(gl_FragColor.rgb, photoHorizon, smoothstep(0.55, 0.98, length(vPhotoWorld.xy - photoCentre.xy) / photoReach));`,
      );
  };
  landMaterial.customProgramCacheKey = () => "photo:land";
  const landMesh = new THREE.Mesh(landGeometry, landMaterial);
  landMesh.name = "land";
  landMesh.receiveShadow = true;
  const plainGround = options.ground.material;

  // Aerial perspective: half the light gone at 2.5 km, so the plant itself stays clear.
  const fog = new THREE.FogExp2(horizon.clone(), Math.sqrt(Math.LN2) / 2500);

  // Composer: scene, ambient occlusion, bloom, tone mapping, lens finish.
  const ratio = renderer.getPixelRatio();
  const target = new THREE.WebGLRenderTarget(width * ratio, height * ratio, { type: THREE.HalfFloatType, samples: 4 });
  const composer = new EffectComposer(renderer, target);
  const renderPass = new RenderPass(scene, camera);
  composer.addPass(renderPass);
  const ao = ambientOcclusion(scene, camera, width, height);
  composer.addPass(ao.pass);
  // Only the sun's glints bloom: a lower threshold lets the bright sky veil the whole picture.
  const bloom = new UnrealBloomPass(new THREE.Vector2(width, height), 0.08, 0.3, 2.5);
  composer.addPass(bloom);
  const output = new OutputPass();
  composer.addPass(output);
  const finish = new ShaderPass(FinishShader);
  composer.addPass(finish);
  composer.setSize(width, height);
  const setResolution = (w: number, h: number) => (finish.uniforms.resolution!.value as THREE.Vector2).set(w * renderer.getPixelRatio(), h * renderer.getPixelRatio());
  setResolution(width, height);

  return {
    environment,
    background: cubeTarget.texture,
    horizon,
    enable(on) {
      if (on) {
        scene.background = cubeTarget.texture;
        scene.backgroundRotation.copy(SKY_ROTATION);
        scene.environment = environment;
        scene.environmentRotation.copy(SKY_ROTATION);
        scene.fog = fog;
        options.ground.material = siteGround;
        if (!landMesh.parent) scene.add(landMesh);
      } else {
        scene.backgroundRotation.set(0, 0, 0);
        scene.environmentRotation.set(0, 0, 0);
        scene.fog = null;
        options.ground.material = plainGround;
        landMesh.removeFromParent();
      }
    },
    render(cam) {
      renderPass.camera = cam;
      ao.setCamera(cam);
      // No haze in the plan view: an orthographic camera's depth does not change with its zoom.
      scene.fog = "isPerspectiveCamera" in cam && cam.isPerspectiveCamera === true ? fog : null;
      finish.uniforms.seed!.value = (finish.uniforms.seed!.value + 17.13) % 1000;
      composer.render();
    },
    setSize(w, h) {
      composer.setPixelRatio(renderer.getPixelRatio());
      composer.setSize(w, h);
      setResolution(w, h);
    },
    dispose() {
      ao.pass.dispose();
      bloom.dispose();
      finish.dispose();
      composer.dispose();
      target.dispose();
      cubeTarget.dispose();
      envTarget.dispose();
      output.dispose();
      siteGround.dispose();
      landGeometry.dispose();
      landMaterial.dispose();
    },
  };
}

/** A square of half-width `reach` about `centre` with the ground's rectangle cut out, at z just below 0. */
function frame(hole: THREE.Box3, centre: THREE.Vector3, reach: number): THREE.BufferGeometry {
  const x0 = centre.x - reach;
  const x1 = centre.x + reach;
  const y0 = centre.y - reach;
  const y1 = centre.y + reach;
  const hx0 = Math.max(hole.min.x, x0);
  const hx1 = Math.min(hole.max.x, x1);
  const hy0 = Math.max(hole.min.y, y0);
  const hy1 = Math.min(hole.max.y, y1);
  const z = hole.max.z;
  // South, north, west and east strips.
  const quads: [number, number, number, number][] = [
    [x0, y0, x1, hy0],
    [x0, hy1, x1, y1],
    [x0, hy0, hx0, hy1],
    [hx1, hy0, x1, hy1],
  ];
  const position: number[] = [];
  const normal: number[] = [];
  for (const [ax, ay, bx, by] of quads) {
    if (bx <= ax || by <= ay) continue;
    position.push(ax, ay, z, bx, ay, z, bx, by, z, ax, ay, z, bx, by, z, ax, by, z);
    for (let i = 0; i < 6; i++) normal.push(0, 0, 1);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(position, 3));
  g.setAttribute("normal", new THREE.Float32BufferAttribute(normal, 3));
  g.setAttribute("uv", new THREE.Float32BufferAttribute(new Float32Array((position.length / 3) * 2), 2));
  return g;
}
