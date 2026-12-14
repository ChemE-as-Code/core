/**
 * Draws the scenery of the realistic look (`layoutSite.ts`): one instanced mesh per kind of
 * thing, so a few thousand trees, kerbs and posts cost a handful of draw calls. The group is added
 * to the scene beside the plant, never into it: it is not picked, exported or measured.
 */
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { setGrain, type Grain } from "./layoutPhoto";
import type { Scenery, Slab, Tree, Vehicle } from "./layoutSite";

/** Which layer toggle shows a part of the scenery. */
export type SceneryLayer = "roads" | "areas" | "site" | "buildings";
export const SCENERY_LAYERS: readonly SceneryLayer[] = ["roads", "areas", "site", "buildings"];

export interface SceneryObject {
  group: THREE.Group;
  /** Show or hide the scenery that belongs to a layer. */
  setLayer(layer: string, visible: boolean): void;
  dispose(): void;
}

const COLORS = {
  asphalt: "#55585c",
  kerb: "#c4c0b6",
  marking: "#ecebe6",
  joint: "#6d6a64",
  post: "#8f969c",
  panel: "#7d858c",
  trunk: "#5a4634",
  glass: "#2a3540",
  ballast: "#857d74",
  sleeper: "#8d8881",
  rail: "#6d665f",
  tyre: "#1d1f21",
  chassis: "#2b2d30",
  carGlass: "#1c232b",
};
/** Car paints (sRGB): mostly white, silver, grey and black, a few colours. */
const CAR_PAINT = ["#e9e9e6", "#e9e9e6", "#b9bcbf", "#b9bcbf", "#6e7378", "#25272a", "#25272a", "#1f3550", "#7b1f22", "#3d4a3a"];
/** Tractor cab paints; rail tank car paints. */
const CAB_PAINT = ["#e9e9e6", "#2c5a9e", "#b8322b", "#e9e9e6", "#3f6b3a"];
const RAILCAR_PAINT = ["#2a2b2d", "#c9ccce", "#3b3f44", "#d8d9d6", "#5a3a2a"];
const BALLAST: Grain = { scale: 9, bump: 0.006, rough: 0.05, tint: 0.3, dirt: 0, dust: 0 };
/** Foliage colours from a dark conifer green to a light, dry broadleaf green. */
const FOLIAGE = { conifer: ["#2f4428", "#3a5230", "#2c3f2a"], broadleaf: ["#4b6630", "#5d7638", "#6b7d3c", "#55702f", "#7a8540"] };

const LEAVES: Grain = { scale: 1.6, bump: 0.05, rough: 0.1, tint: 0.22, dirt: 0, dust: 0 };
const ASPHALT: Grain = { scale: 6, bump: 0.002, rough: 0.05, tint: 0.16, dirt: 0, dust: 0 };
const KERB_GRAIN: Grain = { scale: 5, bump: 0.002, rough: 0.05, tint: 0.1, dirt: 0.2, dust: 0 };

/** A unit box with its local z up. */
function unitBox(): THREE.BufferGeometry {
  return new THREE.BoxGeometry(1, 1, 1);
}

function slabs(name: string, list: readonly Slab[], material: THREE.Material, origin: THREE.Vector3, shadows: { cast: boolean; receive: boolean }): THREE.InstancedMesh | null {
  if (!list.length) return null;
  const mesh = new THREE.InstancedMesh(unitBox(), material, list.length);
  mesh.name = name;
  const m = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const z = new THREE.Vector3(0, 0, 1);
  list.forEach((s, i) => {
    q.setFromAxisAngle(z, s.rotationZ);
    m.compose(new THREE.Vector3(s.center[0] - origin.x, s.center[1] - origin.y, s.center[2]), q, new THREE.Vector3(...s.size));
    mesh.setMatrixAt(i, m);
  });
  mesh.position.set(origin.x, origin.y, 0);
  mesh.castShadow = shadows.cast;
  mesh.receiveShadow = shadows.receive;
  mesh.computeBoundingSphere();
  return mesh;
}

/** A crown: tiers of cones (conifer) or a cluster of lumpy balls (broadleaf), unit size, base at z = 0. */
function crownGeometry(kind: Tree["kind"]): THREE.BufferGeometry {
  const parts: THREE.BufferGeometry[] = [];
  if (kind === "conifer") {
    // Three tiers, each narrower and higher; the crown is 1 high and 1 in radius at its base.
    for (const [r, h, z] of [
      [1, 0.5, 0],
      [0.78, 0.45, 0.3],
      [0.52, 0.4, 0.6],
    ] as const) {
      const g = new THREE.ConeGeometry(r, h, 14, 1, false);
      g.rotateX(Math.PI / 2);
      g.translate(0, 0, z + h / 2);
      parts.push(g);
    }
  } else {
    for (const [x, y, z, r] of [
      [0, 0, 0.5, 0.62],
      [0.35, 0.15, 0.4, 0.45],
      [-0.3, 0.25, 0.45, 0.48],
      [0.05, -0.3, 0.75, 0.48],
    ] as const) {
      const g = new THREE.IcosahedronGeometry(r, 1);
      g.translate(x, y, z);
      parts.push(g);
    }
  }
  const merged = mergeGeometries(parts.map((g) => g.toNonIndexed()));
  for (const g of parts) g.dispose();
  // Lumps: push every vertex in or out by a little noise of its position, so the balls and cones
  // are not smooth solids.
  const pos = merged.getAttribute("position") as THREE.BufferAttribute;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const y = pos.getY(i);
    const z = pos.getZ(i);
    const n = Math.sin(x * 7.1 + z * 3.3) * Math.cos(y * 6.7 - z * 2.1);
    const k = 1 + 0.12 * n;
    pos.setXYZ(i, x * k, y * k, z + 0.04 * n);
  }
  merged.computeVertexNormals();
  return merged;
}

function treeMeshes(trees: readonly Tree[], origin: THREE.Vector3, materials: THREE.Material[]): THREE.InstancedMesh[] {
  const out: THREE.InstancedMesh[] = [];
  const trunkMaterial = new THREE.MeshStandardMaterial({ color: COLORS.trunk, roughness: 0.95, metalness: 0 });
  materials.push(trunkMaterial);
  const trunkGeometry = new THREE.CylinderGeometry(0.6, 1, 1, 6, 1);
  trunkGeometry.rotateX(Math.PI / 2);
  trunkGeometry.translate(0, 0, 0.5);
  const trunks = new THREE.InstancedMesh(trunkGeometry, trunkMaterial, trees.length);
  trunks.name = "trunks";
  const m = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const z = new THREE.Vector3(0, 0, 1);
  const color = new THREE.Color();
  trees.forEach((t, i) => {
    // The trunk reaches into the crown: a third of a conifer's height, a little more of a broadleaf's.
    const trunk = t.kind === "conifer" ? t.height * 0.3 : t.height * 0.42;
    q.setFromAxisAngle(z, t.shade * 6.283);
    m.compose(new THREE.Vector3(t.x - origin.x, t.y - origin.y, 0), q, new THREE.Vector3(t.height * 0.018 + 0.08, t.height * 0.018 + 0.08, trunk));
    trunks.setMatrixAt(i, m);
  });
  trunks.position.set(origin.x, origin.y, 0);
  out.push(trunks);
  for (const kind of ["conifer", "broadleaf"] as const) {
    const list = trees.filter((t) => t.kind === kind);
    if (!list.length) continue;
    const material = new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.9, metalness: 0 });
    setGrain(material, LEAVES, origin);
    materials.push(material);
    const crowns = new THREE.InstancedMesh(crownGeometry(kind), material, list.length);
    crowns.name = `${kind}-crowns`;
    const palette = FOLIAGE[kind];
    list.forEach((t, i) => {
      const base = kind === "conifer" ? t.height * 0.18 : t.height * 0.32;
      q.setFromAxisAngle(z, t.shade * 17.1);
      m.compose(new THREE.Vector3(t.x - origin.x, t.y - origin.y, base), q, new THREE.Vector3(t.crown, t.crown * (0.9 + 0.2 * ((t.shade * 7) % 1)), t.height - base));
      crowns.setMatrixAt(i, m);
      color.set(palette[Math.floor(t.shade * palette.length) % palette.length]!);
      crowns.setColorAt(i, color);
    });
    crowns.position.set(origin.x, origin.y, 0);
    out.push(crowns);
  }
  for (const mesh of out) {
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.computeBoundingSphere();
  }
  return out;
}

/** A box from its min and max corner (local frame: x ahead, y left, z up). */
function box(x0: number, y0: number, z0: number, x1: number, y1: number, z1: number): THREE.BufferGeometry {
  const g = new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0);
  g.translate((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
  return g.toNonIndexed();
}

/** A cylinder along x from `x0` to `x1`, radius `r`, its axis at height `z` (and `y`). */
function barrel(x0: number, x1: number, r: number, z: number, y = 0, segments = 16): THREE.BufferGeometry {
  const g = new THREE.CylinderGeometry(r, r, x1 - x0, segments, 1);
  g.rotateZ(Math.PI / 2);
  g.translate((x0 + x1) / 2, y, z);
  return g.toNonIndexed();
}

/** Wheels (axles across y) at the given x, radius `r`, track `track`. */
function wheels(xs: readonly number[], r: number, track: number, width = 0.25): THREE.BufferGeometry[] {
  const out: THREE.BufferGeometry[] = [];
  for (const x of xs)
    for (const y of [-track / 2, track / 2]) {
      const g = new THREE.CylinderGeometry(r, r, width, 12, 1);
      g.translate(x, y, r);
      out.push(g.toNonIndexed());
    }
  return out;
}

function merged(parts: THREE.BufferGeometry[]): THREE.BufferGeometry {
  const g = mergeGeometries(parts);
  for (const p of parts) p.dispose();
  return g;
}

/**
 * The parts of each kind of vehicle, by what colours them: `paint` takes the instance colour,
 * the others a fixed material. Sizes of a typical car (4.5 m), a road tanker (16.5 m articulated)
 * and a rail tank car (15 m over buffers).
 */
function vehicleParts(kind: Vehicle["kind"]): { paint: THREE.BufferGeometry; glass?: THREE.BufferGeometry; dark: THREE.BufferGeometry; metal?: THREE.BufferGeometry } {
  if (kind === "car")
    return {
      paint: merged([box(-2.25, -0.88, 0.3, 2.25, 0.88, 0.95), box(-1.25, -0.8, 1.42, 0.85, 0.8, 1.48)]),
      glass: merged([box(-1.3, -0.78, 0.95, 0.95, 0.78, 1.42)]),
      dark: merged(wheels([-1.4, 1.4], 0.32, 1.55, 0.22)),
    };
  if (kind === "tanker")
    return {
      // The tractor's cab and the tank's end caps.
      paint: merged([box(5.9, -1.25, 1.1, 8.25, 1.25, 3.7)]),
      glass: merged([box(8.22, -1.15, 2.5, 8.28, 1.15, 3.4)]),
      dark: merged([box(-8.25, -1.15, 0.85, 7.8, 1.15, 1.15), ...wheels([7.1, 4.9, 3.6, -5.2, -6.5, -7.8], 0.5, 2.0, 0.5)]),
      metal: merged([barrel(-8.1, 5.4, 1.25, 2.4, 0, 20), box(-0.6, -0.15, 3.6, 0.6, 0.15, 3.8)]),
    };
  return {
    paint: merged([barrel(-6.3, 6.3, 1.45, 2.25, 0, 20), box(-0.5, -0.5, 3.6, 0.5, 0.5, 3.85)]),
    dark: merged([
      box(-7.5, -1.3, 0.75, 7.5, 1.3, 1.0),
      box(-6.3, -1.2, 0, -3.7, 1.2, 0.85),
      box(3.7, -1.2, 0, 6.3, 1.2, 0.85),
      barrel(-7.5, -7.2, 0.2, 0.9, -0.85, 8),
      barrel(-7.5, -7.2, 0.2, 0.9, 0.85, 8),
      barrel(7.2, 7.5, 0.2, 0.9, -0.85, 8),
      barrel(7.2, 7.5, 0.2, 0.9, 0.85, 8),
    ]),
  };
}

function vehicleMeshes(list: readonly Vehicle[], origin: THREE.Vector3, materials: THREE.Material[]): THREE.InstancedMesh[] {
  const out: THREE.InstancedMesh[] = [];
  const paint = new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.35, metalness: 0.45 });
  const glass = new THREE.MeshStandardMaterial({ color: COLORS.carGlass, roughness: 0.08, metalness: 0.6 });
  const dark = new THREE.MeshStandardMaterial({ color: COLORS.chassis, roughness: 0.8, metalness: 0.2 });
  const metal = new THREE.MeshStandardMaterial({ color: "#dfe3e6", roughness: 0.38, metalness: 0.5 });
  materials.push(paint, glass, dark, metal);
  const m = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const z = new THREE.Vector3(0, 0, 1);
  const one = new THREE.Vector3(1, 1, 1);
  const color = new THREE.Color();
  for (const kind of ["car", "tanker", "railcar"] as const) {
    const of = list.filter((v) => v.kind === kind);
    if (!of.length) continue;
    const parts = vehicleParts(kind);
    const palette = kind === "car" ? CAR_PAINT : kind === "tanker" ? CAB_PAINT : RAILCAR_PAINT;
    for (const [name, geometry, material] of [
      ["paint", parts.paint, paint],
      ["glass", parts.glass, glass],
      ["dark", parts.dark, dark],
      ["metal", parts.metal, metal],
    ] as const) {
      if (!geometry) continue;
      const mesh = new THREE.InstancedMesh(geometry, material, of.length);
      mesh.name = `${kind}-${name}`;
      of.forEach((v, i) => {
        q.setFromAxisAngle(z, v.heading);
        m.compose(new THREE.Vector3(v.x - origin.x, v.y - origin.y, v.z), q, one);
        mesh.setMatrixAt(i, m);
        if (name === "paint") mesh.setColorAt(i, color.set(palette[Math.floor(v.shade * palette.length) % palette.length]!));
      });
      mesh.position.set(origin.x, origin.y, 0);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      mesh.computeBoundingSphere();
      out.push(mesh);
    }
  }
  return out;
}

/** The three.js objects of a scenery; `origin` keeps the instance coordinates small. */
export function sceneryObject(scenery: Scenery, origin: THREE.Vector3): SceneryObject {
  const group = new THREE.Group();
  group.name = "scenery";
  const layers: Record<SceneryLayer, THREE.Group> = { roads: new THREE.Group(), areas: new THREE.Group(), site: new THREE.Group(), buildings: new THREE.Group() };
  for (const [name, g] of Object.entries(layers)) {
    g.name = `scenery:${name}`;
    group.add(g);
  }
  const materials: THREE.Material[] = [];
  const material = (color: string, extra: THREE.MeshStandardMaterialParameters = {}, grain: Grain | null = null) => {
    const m = new THREE.MeshStandardMaterial({ color, roughness: 0.92, metalness: 0, ...extra });
    if (grain) setGrain(m, grain, origin);
    materials.push(m);
    return m;
  };
  // Painted lines and joints lie on their slab: pulled towards the camera, so they never fight it.
  const decal = { polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4 };
  const add = (layer: SceneryLayer, mesh: THREE.Object3D | null) => mesh && layers[layer].add(mesh);
  add("roads", slabs("asphalt", scenery.asphalt, material(COLORS.asphalt, {}, ASPHALT), origin, { cast: false, receive: true }));
  add("roads", slabs("kerbs", scenery.kerbs, material(COLORS.kerb, {}, KERB_GRAIN), origin, { cast: true, receive: true }));
  add("roads", slabs("markings", scenery.markings, material(COLORS.marking, { roughness: 0.7, ...decal }), origin, { cast: false, receive: true }));
  add("areas", slabs("bay-lines", scenery.bayLines, material(COLORS.marking, { roughness: 0.7, ...decal }), origin, { cast: false, receive: true }));
  add("areas", slabs("joints", scenery.joints, material(COLORS.joint, { roughness: 1, ...decal }), origin, { cast: false, receive: true }));
  add("site", slabs("fence-posts", scenery.fencePosts, material(COLORS.post, { metalness: 0.5, roughness: 0.5 }), origin, { cast: true, receive: true }));
  add(
    "site",
    slabs("fence-mesh", scenery.fencePanels, material(COLORS.panel, { transparent: true, opacity: 0.28, depthWrite: false, side: THREE.DoubleSide, metalness: 0.4, roughness: 0.6 }), origin, { cast: false, receive: false }),
  );
  if (scenery.trees.length) for (const mesh of treeMeshes(scenery.trees, origin, materials)) layers.site.add(mesh);
  // Glass a little proud of the cladding: it reflects the sky.
  add("buildings", slabs("windows", scenery.windows, material(COLORS.glass, { roughness: 0.06, metalness: 0.7, envMapIntensity: 1.4 }), origin, { cast: false, receive: true }));
  add("roads", slabs("ballast", scenery.ballast, material(COLORS.ballast, { roughness: 1 }, BALLAST), origin, { cast: false, receive: true }));
  add("roads", slabs("sleepers", scenery.sleepers, material(COLORS.sleeper, {}, KERB_GRAIN), origin, { cast: true, receive: true }));
  add("roads", slabs("rails", scenery.rails, material(COLORS.rail, { roughness: 0.4, metalness: 0.8 }), origin, { cast: true, receive: true }));
  for (const mesh of vehicleMeshes(scenery.vehicles.filter((v) => v.kind === "railcar"), origin, materials)) layers.roads.add(mesh);
  for (const mesh of vehicleMeshes(scenery.vehicles.filter((v) => v.kind !== "railcar"), origin, materials)) layers.areas.add(mesh);
  return {
    group,
    setLayer(layer, visible) {
      if (layer in layers) layers[layer as SceneryLayer].visible = visible;
    },
    dispose() {
      group.traverse((o) => {
        if (o instanceof THREE.Mesh) o.geometry.dispose();
        if (o instanceof THREE.InstancedMesh) o.dispose();
      });
      for (const m of materials) m.dispose();
    },
  };
}
