/**
 * The scenery of the realistic look, derived from the site plan: kerbs and white lines on the
 * roads, joints in the concrete of the paved areas, a fence along the site boundary with gates
 * where the roads leave, the roads running on beyond the site, and trees in a belt around the
 * site and on its open ground; windows in the buildings' walls; sleepers under the railways and
 * a few rail tank cars on them; cars in the car parks and tankers in the loading bays. None of it
 * is engineering data: it is not picked, exported or checked, and the same plan always gives the
 * same scenery (a seeded random).
 *
 * No three.js here, so the placement rules are unit tested; `layoutScenery.ts` draws it.
 */
import type { XY } from "@/api";
import type { Box3 } from "./layoutModel";
import { AREA_THICKNESS, offsetPolyline, RAIL, ROAD_THICKNESS, type SceneSpec, type Vec3, type WallPanel } from "./layoutScene";

/** A box: centre, full size and rotation about +z (radians). */
export interface Slab {
  center: Vec3;
  size: Vec3;
  rotationZ: number;
}

export interface Tree {
  x: number;
  y: number;
  /** Overall height, m. */
  height: number;
  /** Crown radius, m. */
  crown: number;
  kind: "conifer" | "broadleaf";
  /** 0..1: picks the foliage shade. */
  shade: number;
}

/** A vehicle standing on the ground (or on the rails): its centre, heading (radians) and colour pick. */
export interface Vehicle {
  kind: "car" | "tanker" | "railcar";
  x: number;
  y: number;
  /** Height of the ground (or rail top) it stands on. */
  z: number;
  heading: number;
  /** 0..1: picks the paint. */
  shade: number;
}

export interface Scenery {
  /** The roads where they run on beyond the site. */
  asphalt: Slab[];
  kerbs: Slab[];
  /** Edge and centre lines. */
  markings: Slab[];
  /** Bay and lane lines of the car parks and loading bays. */
  bayLines: Slab[];
  /** Joints in the concrete of the paved areas. */
  joints: Slab[];
  fencePosts: Slab[];
  /** The mesh of the fence between its posts. */
  fencePanels: Slab[];
  trees: Tree[];
  /** Glazing in the buildings' walls. */
  windows: Slab[];
  /** The railways where they run on beyond the site: ballast bed and rails. */
  ballast: Slab[];
  rails: Slab[];
  sleepers: Slab[];
  vehicles: Vehicle[];
}

/** Top of the roads and of the paved areas (the slabs of `layoutScene.ts`). */
export const ROAD_TOP = AREA_THICKNESS + ROAD_THICKNESS;
export const PAD_TOP = AREA_THICKNESS;
export const KERB = { width: 0.2, height: 0.12 };
/** Lines: width, inset of the edge lines from the road's edge, dash and gap of the centre line. */
export const MARKING = { width: 0.12, inset: 0.3, dash: 3, gap: 3 };
/** Roads narrower than this have no centre line (one lane). */
export const TWO_LANES = 5;
/** Concrete joints: pitch and width, m. */
export const JOINT = { pitch: 6, width: 0.05 };
export const FENCE = { height: 2.2, post: 0.08, pitch: 3 };
/** How far the trees reach beyond the site, and how far the roads run on, m. */
export const BELT = 70;
export const ROAD_RUN = 600;
/** Kinds of area paved with concrete; others (reserved ground, car parks) have no joints. */
const PAVED = new Set(["process", "utilities", "storage", "building", "loading", ""]);
/**
 * Windows: a row from `sill` to `head` above each storey of up to `tall` m, a high band of
 * `band` m ending `bandTop` m below the ceiling of a taller hall; `width` wide every `pitch` m,
 * kept `margin` m from a panel's ends and `proud` m off its face.
 */
export const WINDOW = { sill: 1, head: 2.4, tall: 6.5, band: 1.4, bandTop: 1.6, width: 1.6, pitch: 3, ribbon: 2.8, margin: 0.6, proud: 0.03 };
/** Sleepers: pitch, length beyond the gauge, width and depth, m. */
export const SLEEPER = { pitch: 0.65, over: 1.17, width: 0.26, depth: 0.16 };
/** Parking: bay width and depth, aisle width; a car's length. */
export const PARKING = { bay: 2.5, depth: 5, aisle: 6, fill: 0.7 };
/** Truck loading: bay width, a tanker's length; rail tank cars: length over buffers, how many at most. */
export const LOADING = { bay: 4.5, tanker: 16.5, fill: 0.5 };
export const RAILCAR = { length: 15, most: 5 };
/** Item kinds trees keep clear of (anything the plant has above ground). */
const CLEAR_OF = ["equipment", "structure", "rack", "building", "platform", "pipe", "zone", "tray", "duct", "hvac_unit"];

/** A seeded random in [0, 1) (mulberry32). */
export function random(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Distance from `p` to the segment `a`-`b`. */
export function segmentDistance(p: XY, a: XY, b: XY): number {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const l2 = dx * dx + dy * dy;
  const t = l2 ? Math.min(Math.max(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2, 0), 1) : 0;
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}

/** Distance from `p` to a polyline. */
export function polylineDistance(p: XY, points: readonly XY[]): number {
  let d = Infinity;
  for (let i = 1; i < points.length; i++) d = Math.min(d, segmentDistance(p, points[i - 1]!, points[i]!));
  return points.length === 1 ? Math.hypot(p[0] - points[0]![0], p[1] - points[0]![1]) : d;
}

/**
 * The stretches of the segment `a`-`b` (as distances from `a`) where `blocked` is false,
 * sampled every `step` m; stretches shorter than `min` are dropped.
 */
export function freeStretches(a: XY, b: XY, blocked: (p: XY) => boolean, step = 0.25, min = 0.5): [number, number][] {
  const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (length < 1e-9) return [];
  const n = Math.max(1, Math.ceil(length / step));
  const out: [number, number][] = [];
  let start: number | null = null;
  for (let i = 0; i <= n; i++) {
    const s = (i / n) * length;
    const t = s / length;
    const free = !blocked([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
    if (free && start === null) start = s;
    if ((!free || i === n) && start !== null) {
      const end = free ? s : Math.max(start, s - length / n);
      if (end - start >= min) out.push([start, end]);
      start = null;
    }
  }
  return out;
}

/** A flat strip along `a`-`b` from `s0` to `s1` m, `width` wide, `height` thick, its bottom at `z`. */
function strip(a: XY, b: XY, s0: number, s1: number, width: number, height: number, z: number): Slab {
  const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const ux = (b[0] - a[0]) / length;
  const uy = (b[1] - a[1]) / length;
  const mid = (s0 + s1) / 2;
  return { center: [a[0] + ux * mid, a[1] + uy * mid, z + height / 2], size: [s1 - s0, width, height], rotationZ: Math.atan2(uy, ux) };
}

interface Road {
  id: string;
  points: XY[];
  width: number;
}

/** The widest margin any test asks of {@link RoadIndex.near}. */
const MAX_MARGIN = 4;
const INDEX_CELL = 16;

/**
 * The road segments bucketed by plan cell, so the test whether a point is on a road looks at the
 * few segments near it, not at every segment of every road (thousands of samples per road).
 */
export class RoadIndex {
  private cells = new Map<string, { road: Road; a: XY; b: XY }[]>();
  constructor(roads: readonly Road[]) {
    for (const road of roads)
      for (let i = 1; i < road.points.length; i++) {
        const a = road.points[i - 1]!;
        const b = road.points[i]!;
        const reach = road.width / 2 + MAX_MARGIN;
        const [cx0, cy0] = [Math.floor((Math.min(a[0], b[0]) - reach) / INDEX_CELL), Math.floor((Math.min(a[1], b[1]) - reach) / INDEX_CELL)];
        const [cx1, cy1] = [Math.floor((Math.max(a[0], b[0]) + reach) / INDEX_CELL), Math.floor((Math.max(a[1], b[1]) + reach) / INDEX_CELL)];
        for (let cx = cx0; cx <= cx1; cx++)
          for (let cy = cy0; cy <= cy1; cy++) {
            // Only the cells the widened segment reaches, so a long diagonal road fills a band.
            const centre: XY = [(cx + 0.5) * INDEX_CELL, (cy + 0.5) * INDEX_CELL];
            if (segmentDistance(centre, a, b) > reach + INDEX_CELL * Math.SQRT1_2) continue;
            const key = `${cx},${cy}`;
            let list = this.cells.get(key);
            if (!list) this.cells.set(key, (list = []));
            list.push({ road, a, b });
          }
      }
  }
  /** Whether `p` is on a road other than `self`, widened by `margin` (at most 4 m). */
  near(p: XY, margin: number, self?: Road): boolean {
    const list = this.cells.get(`${Math.floor(p[0] / INDEX_CELL)},${Math.floor(p[1] / INDEX_CELL)}`);
    return !!list && list.some((s) => s.road !== self && segmentDistance(p, s.a, s.b) < s.road.width / 2 + Math.min(margin, MAX_MARGIN));
  }
}

/**
 * Where each road leaves the site: its end point on the boundary and the outward direction of its
 * last segment, or nothing for a road that ends inside.
 */
export function roadExits(roads: readonly Road[], site: { width: number; depth: number }, tolerance = 0.5): { road: Road; at: XY; direction: XY }[] {
  const out: { road: Road; at: XY; direction: XY }[] = [];
  const within = (v: number, max: number) => v > -tolerance && v < max + tolerance;
  const onEdge = ([x, y]: XY) =>
    ((Math.abs(x) < tolerance || Math.abs(x - site.width) < tolerance) && within(y, site.depth)) || ((Math.abs(y) < tolerance || Math.abs(y - site.depth) < tolerance) && within(x, site.width));
  for (const road of roads) {
    const n = road.points.length;
    if (n < 2) continue;
    for (const [end, before] of [
      [road.points[0]!, road.points[1]!],
      [road.points[n - 1]!, road.points[n - 2]!],
    ] as [XY, XY][]) {
      if (!onEdge(end)) continue;
      const dx = end[0] - before[0];
      const dy = end[1] - before[1];
      const l = Math.hypot(dx, dy);
      if (l < 1e-9) continue;
      const direction: XY = [dx / l, dy / l];
      // Outward: the step goes past the boundary.
      const [px, py] = [end[0] + direction[0], end[1] + direction[1]];
      if (px >= 0 && py >= 0 && px <= site.width && py <= site.depth) continue;
      out.push({ road, at: end, direction });
    }
  }
  return out;
}

/** The windows of one wall panel: rows per storey, on the face away from the building's inside. */
export function panelWindows(panel: WallPanel): Slab[] {
  const out: Slab[] = [];
  const [length, thick, height] = panel.size;
  const [ux, uy] = [Math.cos(panel.rotationZ), Math.sin(panel.rotationZ)];
  let [nx, ny] = [-uy, ux];
  if ((panel.center[0] - panel.inside[0]) * nx + (panel.center[1] - panel.inside[1]) * ny < 0) [nx, ny] = [-nx, -ny];
  const bottom = panel.center[2] - height / 2;
  const top = panel.center[2] + height / 2;
  const off = thick / 2 + WINDOW.proud;
  for (const [elevation, storey] of panel.storeys) {
    const tall = storey > WINDOW.tall;
    const [z0, z1] = tall ? [elevation + storey - WINDOW.bandTop - WINDOW.band, elevation + storey - WINDOW.bandTop] : [elevation + WINDOW.sill, elevation + Math.min(WINDOW.head, storey - 0.6)];
    // Only where the panel covers the whole row (not on the strip over a door).
    if (z1 <= z0 || z0 < bottom + 0.2 || z1 > top - 0.2) continue;
    const width = tall ? WINDOW.ribbon : WINDOW.width;
    const n = Math.floor((length - 2 * WINDOW.margin + (WINDOW.pitch - width)) / WINDOW.pitch);
    if (n < 1) continue;
    for (let k = 0; k < n; k++) {
      const s = (k - (n - 1) / 2) * WINDOW.pitch;
      out.push({ center: [panel.center[0] + ux * s + nx * off, panel.center[1] + uy * s + ny * off, (z0 + z1) / 2], size: [width, 0.06, z1 - z0], rotationZ: panel.rotationZ });
    }
  }
  return out;
}

/** The two axes of an area's box: along its longer side first. */
function areaAxes(box: readonly [number, number, number, number]): { x0: number; y0: number; x1: number; y1: number; alongX: boolean; long: number; short: number } {
  const [x0, y0, x1, y1] = [Math.min(box[0], box[2]), Math.min(box[1], box[3]), Math.max(box[0], box[2]), Math.max(box[1], box[3])];
  const alongX = x1 - x0 >= y1 - y0;
  return { x0, y0, x1, y1, alongX, long: alongX ? x1 - x0 : y1 - y0, short: alongX ? y1 - y0 : x1 - x0 };
}

/**
 * A car park: rows of bays along its longer side, two rows facing each other across an aisle
 * (one row and an aisle, or one row alone, where it is too narrow), the bay lines, and cars in
 * about `PARKING.fill` of the bays.
 */
export function carPark(box: readonly [number, number, number, number], rand: () => number): { markings: Slab[]; vehicles: Vehicle[] } {
  const { x0, y0, alongX, long, short } = areaAxes(box);
  const markings: Slab[] = [];
  const vehicles: Vehicle[] = [];
  // Rows across the short side: [offset of the row's back, facing +1 (towards +across) or -1].
  const rows: [number, number][] = [];
  const module = 2 * PARKING.depth + PARKING.aisle;
  const modules = Math.floor(short / module);
  let used = modules * module;
  for (let m = 0; m < modules; m++) rows.push([m * module, 1], [m * module + module - PARKING.depth, -1]);
  if (short - used >= PARKING.depth + PARKING.aisle) {
    rows.push([used, 1]);
    used += PARKING.depth + PARKING.aisle;
  } else if (!modules && short >= PARKING.depth) {
    rows.push([0, 1]);
    used = PARKING.depth;
  }
  const start = (short - used) / 2;
  const n = Math.floor((long - 1) / PARKING.bay);
  if (n < 1) return { markings, vehicles };
  const first = (long - n * PARKING.bay) / 2;
  // Plan point from (along, across) in the area's frame.
  const at = (a: number, c: number): XY => (alongX ? [x0 + a, y0 + c] : [x0 + c, y0 + a]);
  const across = alongX ? Math.PI / 2 : 0;
  for (const [back, facing] of rows) {
    const c0 = start + back;
    for (let k = 0; k <= n; k++) {
      const a = first + k * PARKING.bay;
      const [p, q] = [at(a, c0 + 0.1), at(a, c0 + PARKING.depth - 0.1)];
      markings.push(strip(p, q, 0, Math.hypot(q[0] - p[0], q[1] - p[1]), 0.1, 0.01, PAD_TOP));
      if (k === n || rand() >= PARKING.fill) continue;
      const [x, y] = at(a + PARKING.bay / 2 + (rand() - 0.5) * 0.3, c0 + PARKING.depth / 2 + (rand() - 0.5) * 0.4);
      // Nose in (towards the back of the bay) or reversed in.
      const nose = rand() < 0.7 ? -facing : facing;
      vehicles.push({ kind: "car", x, y, z: PAD_TOP, heading: across + (nose < 0 ? Math.PI : 0) + (rand() - 0.5) * 0.06, shade: rand() });
    }
  }
  return { markings, vehicles };
}

/** A truck loading bay: lanes across its short side, a tanker in the first and in about half the others. */
export function loadingBay(box: readonly [number, number, number, number], rand: () => number): { markings: Slab[]; vehicles: Vehicle[] } {
  const { x0, y0, alongX, long, short } = areaAxes(box);
  const markings: Slab[] = [];
  const vehicles: Vehicle[] = [];
  const n = Math.floor(short / LOADING.bay);
  if (!n || long < LOADING.tanker + 1) return { markings, vehicles };
  const start = (short - n * LOADING.bay) / 2;
  const at = (a: number, c: number): XY => (alongX ? [x0 + a, y0 + c] : [x0 + c, y0 + a]);
  for (let k = 0; k <= n; k++) {
    const c = start + k * LOADING.bay;
    const [p, q] = [at(0.5, c), at(long - 0.5, c)];
    markings.push(strip(p, q, 0, long - 1, 0.15, 0.01, PAD_TOP));
  }
  for (let k = 0; k < n; k++) {
    if (k > 0 && rand() >= LOADING.fill) continue;
    const [x, y] = at(long / 2 + (rand() - 0.5) * Math.max(0, long - LOADING.tanker - 1), start + (k + 0.5) * LOADING.bay);
    vehicles.push({ kind: "tanker", x, y, z: PAD_TOP, heading: (alongX ? 0 : Math.PI / 2) + (rand() < 0.5 ? Math.PI : 0), shade: rand() });
  }
  return { markings, vehicles };
}

/** The scenery of a scene (see the module comment); `seed` varies the trees, cars and rail cars. */
export function buildScenery(spec: Pick<SceneSpec, "site" | "ground" | "itemBounds">, seed = 1): Scenery {
  const out: Scenery = { asphalt: [], kerbs: [], markings: [], joints: [], fencePosts: [], fencePanels: [], trees: [], bayLines: [], windows: [], ballast: [], rails: [], sleepers: [], vehicles: [] };
  const roads: Road[] = spec.ground.roads.filter((r) => r.points.length >= 2 && r.width > 0);
  const railways = (spec.ground.railways ?? []).filter((r) => r.points.length >= 2 && r.gauge > 0);
  const site = spec.site;
  const vehicles = random(seed * 7919 + 17);

  for (const panel of spec.ground.walls ?? []) out.windows.push(...panelWindows(panel));

  // The railways: sleepers along them, inside the site and where they run on beyond it.
  const beds: Road[] = railways.map((r) => ({ id: `rail:${r.id}`, points: r.points, width: Math.min(r.gauge + RAIL.bed, r.width) }));
  const railRuns: Road[] = (site ? roadExits(beds, site) : []).map(({ road, at, direction }) => ({
    id: `${road.id}:run`,
    points: [at, [at[0] + direction[0] * ROAD_RUN, at[1] + direction[1] * ROAD_RUN]],
    width: road.width,
  }));
  const gauges = new Map(beds.map((b, i) => [b.id, railways[i]!.gauge]));
  for (const run of railRuns) {
    const [a, b] = run.points as [XY, XY];
    const gauge = gauges.get(run.id.slice(0, -4)) ?? 1.435;
    out.ballast.push(strip(a, b, 0, ROAD_RUN, run.width, RAIL.bedHeight, 0));
    const rails = offsetPolyline([a, b], gauge / 2);
    for (const side of [rails.left, rails.right]) out.rails.push(strip(side[0]!, side[1]!, 0, ROAD_RUN, RAIL.rail, RAIL.rail, RAIL.sleeperTop));
  }
  for (const bed of [...beds, ...railRuns]) {
    const gauge = gauges.get(bed.id.endsWith(":run") ? bed.id.slice(0, -4) : bed.id) ?? 1.435;
    for (let i = 1; i < bed.points.length; i++) {
      const [a, b] = [bed.points[i - 1]!, bed.points[i]!];
      const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
      for (let s = SLEEPER.pitch / 2; s < length; s += SLEEPER.pitch) out.sleepers.push(strip(a, b, s - SLEEPER.width / 2, s + SLEEPER.width / 2, gauge + SLEEPER.over, SLEEPER.depth, RAIL.sleeperTop - SLEEPER.depth));
    }
  }
  // Rail tank cars: a short train on the longest straight stretch of each siding inside the site.
  for (const railway of railways) {
    let best: [XY, XY, number] | null = null;
    for (let i = 1; i < railway.points.length; i++) {
      const [a, b] = [railway.points[i - 1]!, railway.points[i]!];
      const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (!best || length > best[2]) best = [a, b, length];
    }
    if (!best) continue;
    const [a, b, length] = best;
    const count = Math.min(RAILCAR.most, Math.floor((length * 0.7) / RAILCAR.length));
    if (count < 1) continue;
    const [ux, uy] = [(b[0] - a[0]) / length, (b[1] - a[1]) / length];
    const train = count * RAILCAR.length;
    const s0 = (length - train) * (0.2 + 0.6 * vehicles()) + RAILCAR.length / 2;
    for (let k = 0; k < count; k++) {
      const s = s0 + k * RAILCAR.length;
      out.vehicles.push({ kind: "railcar", x: a[0] + ux * s, y: a[1] + uy * s, z: RAIL.sleeperTop + RAIL.rail, heading: Math.atan2(uy, ux), shade: vehicles() });
    }
  }

  // Cars in the car parks, tankers in the loading bays.
  for (const area of spec.ground.areas) {
    const placed = area.kind === "parking" ? carPark(area.box, vehicles) : area.kind === "loading" ? loadingBay(area.box, vehicles) : null;
    if (!placed) continue;
    out.bayLines.push(...placed.markings);
    out.vehicles.push(...placed.vehicles);
  }

  // The roads beyond the site: straight on from where they leave it.
  const exits = site ? roadExits(roads, site) : [];
  const runs: Road[] = exits.map(({ road, at, direction }) => ({
    id: `${road.id}:run`,
    points: [at, [at[0] + direction[0] * ROAD_RUN, at[1] + direction[1] * ROAD_RUN]],
    width: road.width,
  }));
  for (const run of runs) {
    const [a, b] = run.points as [XY, XY];
    // Just below the site's roads, on the land.
    out.asphalt.push(strip(a, b, 0, ROAD_RUN, run.width, ROAD_THICKNESS, -0.01));
  }
  const all = [...roads, ...runs];
  // The railways count as roads for the kerbs (open at a level crossing), the gates and the trees.
  const index = new RoadIndex([...all, ...beds, ...railRuns]);

  for (const road of all) {
    const top = runs.includes(road) ? ROAD_THICKNESS - 0.01 : ROAD_TOP;
    const half = road.width / 2;
    const { left, right } = offsetPolyline(road.points, half + KERB.width / 2);
    const lines = offsetPolyline(road.points, half - MARKING.inset - MARKING.width / 2);
    for (let i = 1; i < road.points.length; i++) {
      // Kerbs along both edges, open where another road joins (inside the site only).
      if (!runs.includes(road))
        for (const edge of [left, right]) {
          const [a, b] = [edge[i - 1]!, edge[i]!];
          for (const [s0, s1] of freeStretches(a, b, (p) => index.near(p, 0.05, road))) out.kerbs.push(strip(a, b, s0, s1, KERB.width, KERB.height, top));
        }
      // Edge lines, stopped short of the other roads.
      for (const edge of [lines.left, lines.right]) {
        const [a, b] = [edge[i - 1]!, edge[i]!];
        for (const [s0, s1] of freeStretches(a, b, (p) => index.near(p, 1, road))) out.markings.push(strip(a, b, s0, s1, MARKING.width, 0.01, top));
      }
      // The dashed centre line of a two-lane road.
      if (road.width >= TWO_LANES) {
        const [a, b] = [road.points[i - 1]!, road.points[i]!];
        for (const [s0, s1] of freeStretches(a, b, (p) => index.near(p, 1.5, road)))
          for (let s = s0; s + 0.5 < s1; s += MARKING.dash + MARKING.gap) out.markings.push(strip(a, b, s, Math.min(s + MARKING.dash, s1), MARKING.width, 0.01, top));
      }
    }
  }

  // Joints in the paved areas, on a grid from each area's south-west corner.
  for (const area of spec.ground.areas) {
    if (!PAVED.has(area.kind)) continue;
    const [x0, y0] = [Math.min(area.box[0], area.box[2]), Math.min(area.box[1], area.box[3])];
    const [x1, y1] = [Math.max(area.box[0], area.box[2]), Math.max(area.box[1], area.box[3])];
    for (let x = x0 + JOINT.pitch; x < x1 - 0.5; x += JOINT.pitch) out.joints.push(strip([x, y0], [x, y1], 0, y1 - y0, JOINT.width, 0.01, PAD_TOP));
    for (let y = y0 + JOINT.pitch; y < y1 - 0.5; y += JOINT.pitch) out.joints.push(strip([x0, y], [x1, y], 0, x1 - x0, JOINT.width, 0.01, PAD_TOP));
  }

  if (!site) return out;

  // The fence on the boundary, with a gate gap where a road leaves.
  const corners: XY[] = [
    [0, 0],
    [site.width, 0],
    [site.width, site.depth],
    [0, site.depth],
  ];
  // Open wherever a road (or its run on) covers the boundary, whatever the angle it crosses at.
  const gate = (p: XY) => index.near(p, 1.5);
  for (let i = 0; i < 4; i++) {
    const a = corners[i]!;
    const b = corners[(i + 1) % 4]!;
    for (const [s0, s1] of freeStretches(a, b, gate, 0.25, 1)) {
      out.fencePanels.push(strip(a, b, s0, s1, 0.02, FENCE.height - 0.1, 0.05));
      // Posts at both ends of a run and every pitch between.
      const n = Math.max(1, Math.round((s1 - s0) / FENCE.pitch));
      for (let k = 0; k <= n; k++) {
        const s = s0 + ((s1 - s0) * k) / n;
        const post = strip(a, b, s - FENCE.post / 2, s + FENCE.post / 2, FENCE.post, FENCE.height, 0);
        out.fencePosts.push(post);
      }
    }
  }

  // Trees: a jittered grid, kept where the ground is free.
  const rand = random(seed);
  const plant: Box3[] = [];
  for (const [key, box] of spec.itemBounds) if (CLEAR_OF.includes(key.slice(0, key.indexOf(":")))) plant.push(box);
  const inBox = (p: XY, box: Box3, margin: number) => p[0] > box.min[0] - margin && p[0] < box.max[0] + margin && p[1] > box.min[1] - margin && p[1] < box.max[1] + margin;
  const inArea = (p: XY, margin: number) =>
    spec.ground.areas.some((a) => p[0] > Math.min(a.box[0], a.box[2]) - margin && p[0] < Math.max(a.box[0], a.box[2]) + margin && p[1] > Math.min(a.box[1], a.box[3]) - margin && p[1] < Math.max(a.box[1], a.box[3]) + margin);
  /** Metres outside the site (negative inside). */
  const outside = ([x, y]: XY) => Math.max(-x, -y, x - site.width, y - site.depth);
  const cell = 6.5;
  for (let gx = -BELT; gx < site.width + BELT; gx += cell)
    for (let gy = -BELT; gy < site.depth + BELT; gy += cell) {
      const p: XY = [gx + rand() * cell, gy + rand() * cell];
      const [r1, r2, r3, r4] = [rand(), rand(), rand(), rand()];
      const d = outside(p);
      // Dense next to the fence, thinning out towards the fields; inside, scattered on free ground.
      const keep = d > 0 ? (d < 4 ? 0 : d < 30 ? 0.8 : 0.8 * Math.max(0, 1 - (d - 30) / (BELT - 30))) : d > -5 ? 0 : 0.22;
      if (r1 >= keep) continue;
      if (index.near(p, 4)) continue;
      if (inArea(p, 4) || plant.some((b) => inBox(p, b, 5))) continue;
      const conifer = r2 < 0.35;
      const height = conifer ? 9 + r3 * 8 : 6 + r3 * 7;
      out.trees.push({ x: p[0], y: p[1], height, crown: height * (conifer ? 0.22 : 0.34), kind: conifer ? "conifer" : "broadleaf", shade: r4 });
    }
  return out;
}
