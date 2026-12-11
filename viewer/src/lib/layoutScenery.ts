/**
 * Draws the scenery of the realistic look (`layoutSite.ts`): one instanced mesh per kind of
 * thing, so a few thousand trees, kerbs and posts cost a handful of draw calls. The group is added
 * to the scene beside the plant, never into it: it is not picked, exported or measured.
 */
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { setGrain, type Grain } from "./layoutPhoto";
import type { Scenery, Slab, Tree } from "./layoutSite";

/** Which layer toggle shows a part of the scenery. */
export type SceneryLayer = "roads" | "areas" | "site";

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
};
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

/** The three.js objects of a scenery; `origin` keeps the instance coordinates small. */
export function sceneryObject(scenery: Scenery, origin: THREE.Vector3): SceneryObject {
  const group = new THREE.Group();
  group.name = "scenery";
  const layers: Record<SceneryLayer, THREE.Group> = { roads: new THREE.Group(), areas: new THREE.Group(), site: new THREE.Group() };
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
  add("areas", slabs("joints", scenery.joints, material(COLORS.joint, { roughness: 1, ...decal }), origin, { cast: false, receive: true }));
  add("site", slabs("fence-posts", scenery.fencePosts, material(COLORS.post, { metalness: 0.5, roughness: 0.5 }), origin, { cast: true, receive: true }));
  add(
    "site",
    slabs("fence-mesh", scenery.fencePanels, material(COLORS.panel, { transparent: true, opacity: 0.28, depthWrite: false, side: THREE.DoubleSide, metalness: 0.4, roughness: 0.6 }), origin, { cast: false, receive: false }),
  );
  if (scenery.trees.length) for (const mesh of treeMeshes(scenery.trees, origin, materials)) layers.site.add(mesh);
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
