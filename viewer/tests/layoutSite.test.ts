/**
 * The scenery of the realistic look: kerbs, lines and joints where the plan has roads and paving,
 * a fence with gates where the roads leave the site, and trees only on free ground.
 */
import { describe, expect, it } from "vitest";
import type { Layout, XY } from "@/api";
import type { Box3 } from "@/lib/layoutModel";
import { buildScene, wallPanels } from "@/lib/layoutScene";
import { BELT, buildScenery, carPark, FENCE, freeStretches, KERB, LOADING, loadingBay, panelWindows, PARKING, polylineDistance, random, RAILCAR, roadExits, type Slab, WINDOW } from "@/lib/layoutSite";
import asuJson from "./fixtures/layout-asu.json";

const asu = asuJson as unknown as Layout;
const spec = buildScene(asu);
const scenery = buildScenery(spec);
const roads = spec.ground.roads;
const site = spec.site!;

/** The two ends of a slab's long axis. */
function ends(s: Slab): [XY, XY] {
  const dx = (Math.cos(s.rotationZ) * s.size[0]) / 2;
  const dy = (Math.sin(s.rotationZ) * s.size[0]) / 2;
  return [
    [s.center[0] - dx, s.center[1] - dy],
    [s.center[0] + dx, s.center[1] + dy],
  ];
}

describe("free stretches", () => {
  it("cuts a segment where it is blocked", () => {
    const out = freeStretches([0, 0], [10, 0], ([x]) => x > 4 && x < 6);
    expect(out).toHaveLength(2);
    expect(out[0]![0]).toBe(0);
    expect(out[0]![1]).toBeCloseTo(4, 0);
    expect(out[1]![0]).toBeCloseTo(6, 0);
    expect(out[1]![1]).toBe(10);
  });

  it("drops what is too short, and a segment of no length", () => {
    expect(freeStretches([0, 0], [10, 0], ([x]) => x > 0.3)).toEqual([]);
    expect(freeStretches([1, 1], [1, 1], () => false)).toEqual([]);
  });
});

describe("the ASU's scenery", () => {
  it("runs the roads on where they meet the boundary, outwards only", () => {
    const exits = roadExits(roads, site);
    // R1, R2 and R3 cross the plot from x 0 to x 200; R4 and R5 end on other roads inside.
    expect(exits.map((e) => `${e.road.id}:${e.direction[0]}`).sort()).toEqual(["R1:-1", "R1:1", "R2:-1", "R2:1", "R3:-1", "R3:1"]);
    expect(scenery.asphalt).toHaveLength(6);
    for (const slab of scenery.asphalt) {
      const [a, b] = ends(slab);
      // Both ends of a run outside the plot or on its edge.
      for (const [x] of [a, b]) expect(x <= 0.01 || x >= site.width - 0.01).toBe(true);
    }
  });

  it("puts kerbs along the roads, open where another road joins", () => {
    expect(scenery.kerbs.length).toBeGreaterThan(10);
    for (const kerb of scenery.kerbs) {
      const centre: XY = [kerb.center[0], kerb.center[1]];
      // Every kerb runs beside its road: half a road and half a kerb from the nearest centreline.
      const nearest = Math.min(...roads.map((r) => polylineDistance(centre, r.points) - r.width / 2));
      expect(nearest).toBeCloseTo(KERB.width / 2, 2);
      // Never across another road: both ends are off every other road's carriageway.
      for (const end of ends(kerb)) {
        const on = roads.filter((r) => polylineDistance(end, r.points) < r.width / 2 - 0.05);
        expect(on).toEqual([]);
      }
    }
    // The west road R4 meets R1 at (9, 8): R1's north kerb has a gap there, its south kerb none.
    const north = scenery.kerbs.filter((k) => Math.abs(k.center[1] - 11.1) < 0.01 && Math.abs(k.rotationZ) < 1e-6);
    const south = scenery.kerbs.filter((k) => Math.abs(k.center[1] - 4.9) < 0.01 && Math.abs(k.rotationZ) < 1e-6);
    expect(north.length).toBeGreaterThanOrEqual(2);
    expect(north.every((k) => ends(k)[1][0] <= 6 || ends(k)[0][0] >= 12)).toBe(true);
    expect(south.some((k) => ends(k)[0][0] < 9 && ends(k)[1][0] > 9)).toBe(true);
  });

  it("paints lines only on their own road", () => {
    expect(scenery.markings.length).toBeGreaterThan(50);
    for (const line of scenery.markings) {
      const centre: XY = [line.center[0], line.center[1]];
      const on = [...roads, ...roadExits(roads, site).map((e) => ({ id: "run", points: [e.at, [e.at[0] + e.direction[0] * 1000, e.at[1]]] as XY[], width: e.road.width }))].filter(
        (r) => polylineDistance(centre, r.points) < r.width / 2,
      );
      expect(on.length).toBeGreaterThanOrEqual(1);
    }
  });

  it("puts joints in the paved areas only", () => {
    expect(scenery.joints.length).toBeGreaterThan(20);
    const paved = spec.ground.areas.filter((a) => a.kind !== "reserved");
    for (const joint of scenery.joints) {
      const [x, y] = joint.center;
      expect(paved.some((a) => x >= a.box[0] && x <= a.box[2] && y >= a.box[1] && y <= a.box[3])).toBe(true);
    }
  });

  it("fences the boundary, with a gate where each road leaves", () => {
    expect(scenery.fencePanels.length).toBeGreaterThan(4);
    expect(scenery.fencePosts.length).toBeGreaterThan(200);
    for (const panel of scenery.fencePanels) {
      const [x, y] = panel.center;
      // On the boundary.
      expect(Math.min(Math.abs(x), Math.abs(y), Math.abs(x - site.width), Math.abs(y - site.depth))).toBeLessThan(0.01);
      expect(panel.size[2]).toBeLessThanOrEqual(FENCE.height);
      // No panel across a gate.
      for (const end of ends(panel))
        for (const { road, at } of roadExits(roads, site)) expect(Math.hypot(end[0] - at[0], end[1] - at[1])).toBeGreaterThanOrEqual(road.width / 2 + 1);
    }
  });

  it("plants trees on free ground only, the same ones every time", () => {
    const trees = scenery.trees;
    expect(trees.length).toBeGreaterThan(300);
    const solid = [...spec.itemBounds].filter(([key]) => /^(equipment|structure|building):/.test(key)).map(([, box]) => box);
    for (const t of trees) {
      const p: XY = [t.x, t.y];
      for (const r of roads) expect(polylineDistance(p, r.points)).toBeGreaterThan(r.width / 2 + 3.9);
      const outside = Math.max(-t.x, -t.y, t.x - site.width, t.y - site.depth);
      expect(outside).toBeLessThan(BELT + 7);
      // Clear of the fence on both sides.
      expect(Math.abs(outside)).toBeGreaterThan(3.9);
      if (outside < 0) {
        for (const a of spec.ground.areas) expect(t.x > a.box[0] - 4 && t.x < a.box[2] + 4 && t.y > a.box[1] - 4 && t.y < a.box[3] + 4).toBe(false);
        expect(solid.some((box) => t.x > box.min[0] - 5 && t.x < box.max[0] + 5 && t.y > box.min[1] - 5 && t.y < box.max[1] + 5)).toBe(false);
      }
    }
    // Some on the open ground inside the plot (north-west of the storage area).
    expect(trees.some((t) => t.x > 15 && t.x < 100 && t.y > 90 && t.y < 135)).toBe(true);
    expect(buildScenery(spec).trees).toEqual(trees);
    expect(buildScenery(spec, 2).trees).not.toEqual(trees);
  });

  it("has no fence and no trees without a site", () => {
    const bare = buildScenery({ ...spec, site: null });
    expect(bare.fencePanels).toEqual([]);
    expect(bare.trees).toEqual([]);
    expect(bare.asphalt).toEqual([]);
    expect(bare.kerbs.length).toBeGreaterThan(0);
  });
});

describe("other plots", () => {
  type Ground = Parameters<typeof buildScenery>[0];
  const plot = (roads: { id: string; points: XY[]; width: number }[], extra: Partial<Ground> = {}): Ground => ({
    site: { width: 200, depth: 150, name: null },
    ground: { roads, areas: [], railways: [], walls: [] },
    itemBounds: new Map(),
    ...extra,
  });
  const fenceOn = (s: ReturnType<typeof buildScenery>, road: { points: XY[]; width: number }) =>
    s.fencePanels.flatMap((panel) => {
      // Sample along each panel: none of it may stand on the road.
      const [a, b] = ends(panel);
      return Array.from({ length: 201 }, (_, i): XY => [a[0] + ((b[0] - a[0]) * i) / 200, a[1] + ((b[1] - a[1]) * i) / 200]);
    }).filter((p) => polylineDistance(p, road.points) < road.width / 2);

  it("opens the fence for a road that leaves at a shallow angle", () => {
    const road = { id: "D", points: [[100, 75], [0, 75 - 100 * Math.tan(Math.PI / 6)]] as XY[], width: 8 };
    const s = buildScenery(plot([road]));
    expect(fenceOn(s, road)).toEqual([]);
    expect(s.asphalt).toHaveLength(1); // it ends on the west edge and runs on
  });

  it("opens the fence for a road that runs through the boundary", () => {
    const road = { id: "T", points: [[100, 100], [100, -50]] as XY[], width: 6 };
    expect(fenceOn(buildScenery(plot([road])), road)).toEqual([]);
  });

  it("counts an end as an exit only on the boundary itself", () => {
    const exits = roadExits([{ id: "X", points: [[50, 20], [0.3, -40]], width: 6 }], { width: 200, depth: 150 });
    expect(exits).toEqual([]);
  });

  it("keeps trees off plant items outside the site too", () => {
    const box = { min: [-40, 40, 0], max: [-20, 60, 5] } as Box3;
    const s = buildScenery(plot([], { itemBounds: new Map([["equipment:X", box]]) }));
    expect(s.trees.filter((t) => t.x > -45 && t.x < -15 && t.y > 35 && t.y < 65)).toEqual([]);
    expect(s.trees.length).toBeGreaterThan(100);
  });

  it("stays quick on a large site with many bent roads", () => {
    const roads = Array.from({ length: 30 }, (_, k) => ({
      id: `R${k}`,
      points: Array.from({ length: 20 }, (_, i): XY => (k % 2 ? [k * 33, i * 52 + (i % 2) * 5] : [i * 52 + (i % 2) * 5, k * 33])),
      width: 7,
    }));
    const started = performance.now();
    const s = buildScenery({ site: { width: 1000, depth: 1000, name: null }, ground: { roads, areas: [{ id: "A", box: [0, 0, 1000, 1000], kind: "process" }], railways: [], walls: [] }, itemBounds: new Map() });
    expect(s.kerbs.length).toBeGreaterThan(100);
    expect(performance.now() - started).toBeLessThan(4000);
  });
});

describe("windows", () => {
  // A 12 m wall along x at y = 0, 0.2 m thick, 4 m high; the building is to the north.
  const wall = { center: [6, 0, 2] as [number, number, number], size: [12, 0.2, 4] as [number, number, number], rotationZ: 0, inside: [6, 10] as XY, storeys: [[0, 4]] as [number, number][] };

  it("puts a row per storey on the outside face", () => {
    const out = panelWindows(wall);
    expect(out).toHaveLength(Math.floor((12 - 2 * WINDOW.margin + WINDOW.pitch - WINDOW.width) / WINDOW.pitch));
    for (const w of out) {
      expect(w.center[1]).toBeLessThan(-0.1); // south of the wall: away from the inside
      expect(w.center[2] - w.size[2] / 2).toBeCloseTo(WINDOW.sill);
      expect(Math.abs(w.center[0] - 6) + w.size[0] / 2).toBeLessThanOrEqual(6);
    }
    const north = panelWindows({ ...wall, inside: [6, -10] });
    for (const w of north) expect(w.center[1]).toBeGreaterThan(0.1);
  });

  it("gives a tall hall a high band and none on the strip over a door", () => {
    const hall = panelWindows({ ...wall, center: [6, 0, 6], size: [12, 0.2, 12], storeys: [[0, 12]] });
    expect(hall.length).toBeGreaterThan(0);
    for (const w of hall) expect(w.center[2] + w.size[2] / 2).toBeCloseTo(12 - WINDOW.bandTop);
    expect(panelWindows({ ...wall, center: [6, 0, 3.5], size: [12, 0.2, 1], storeys: [[0, 4]] })).toEqual([]);
  });

  it("glazes the ASU's buildings from their wall panels, outside the footprint", () => {
    const panels = spec.ground.walls;
    expect(panels.length).toBeGreaterThan(10);
    expect(scenery.windows.length).toBeGreaterThan(10);
    const footprints = (asu.model?.buildings ?? []).map((b) => b.footprint);
    for (const w of scenery.windows) {
      const inside = footprints.some(([x0, y0, x1, y1]) => w.center[0] > x0 + 0.05 && w.center[0] < x1 - 0.05 && w.center[1] > y0 + 0.05 && w.center[1] < y1 - 0.05);
      expect(inside).toBe(false);
    }
  });
});

describe("buildings without a model", () => {
  const building = (walls?: "all" | "none" | string[]) => ({ id: "B", origin: [10, 10] as XY, width: 12, depth: 8, levels: [{ id: "GF", elevation: 0, height: 4 }], ...(walls ? { walls } : {}) });
  const plain = (b: ReturnType<typeof building>) => ({ ...asu, model: null, buildings: [b] }) as unknown as Layout;

  it("glazes only the clad sides", () => {
    expect(wallPanels(plain(building("all")))).toHaveLength(4);
    expect(wallPanels(plain(building(["north", "east"])))).toHaveLength(2);
    expect(wallPanels(plain(building("none")))).toEqual([]);
    expect(wallPanels(plain(building()))).toHaveLength(4); // an older server: clad all round
  });

  it("marks open and modelled buildings, which the realistic look keeps see-through or hides", () => {
    const open = buildScene(plain(building("none"))).meshes.filter((m) => m.item === "building:B");
    expect(open.length).toBeGreaterThan(0);
    expect(open.every((m) => m.material === "building_open")).toBe(true);
    const modelled = spec.meshes.filter((m) => m.material === "building_modelled");
    expect(new Set(modelled.map((m) => m.item))).toEqual(new Set((asu.model?.buildings ?? []).map((b) => `building:${b.id}`)));
  });
});

describe("railways", () => {
  const ground = (extra: Partial<Parameters<typeof buildScenery>[0]["ground"]> = {}) =>
    buildScenery({
      site: { width: 200, depth: 150, name: null },
      ground: { roads: [{ id: "R", points: [[100, 0], [100, 150]], width: 6 }], areas: [], railways: [{ id: "RW", points: [[0, 40], [200, 40]], gauge: 1.435, width: 4 }], walls: [], ...extra },
      itemBounds: new Map(),
    });
  const s = ground();
  const rail = [[0, 40], [200, 40]] as XY[];

  it("lays sleepers along the siding and on beyond the site both ways", () => {
    expect(s.sleepers.length).toBeGreaterThan((200 + 2 * 600) / 0.65 - 10);
    expect(s.ballast).toHaveLength(2);
    expect(s.rails).toHaveLength(4);
  });

  it("opens the fence and the road's kerbs where the track crosses", () => {
    const fence = s.fencePanels.filter((p) => ends(p).some((e) => polylineDistance(e, rail) < 1));
    expect(fence).toEqual([]);
    const kerbsOnTrack = s.kerbs.filter((k) => ends(k).some(([x, y]) => Math.abs(x - 100) < 4 && Math.abs(y - 40) < 1.5));
    expect(kerbsOnTrack).toEqual([]);
  });

  it("stands a few tank cars on the track, and keeps trees off it", () => {
    const cars = s.vehicles.filter((v) => v.kind === "railcar");
    expect(cars.length).toBe(RAILCAR.most);
    for (const c of cars) expect(Math.abs(c.y - 40)).toBeLessThan(1e-9);
    expect(s.trees.filter((t) => polylineDistance([t.x, t.y], rail) < 3)).toEqual([]);
  });

  it("has no tank cars on a short spur", () => {
    const spur = ground({ railways: [{ id: "S", points: [[0, 40], [15, 40]], gauge: 1.435, width: 4 }] });
    expect(spur.vehicles).toEqual([]);
  });
});

describe("car parks and loading bays", () => {
  it("parks cars in rows across an aisle, inside the area", () => {
    const box: [number, number, number, number] = [10, 20, 40, 36];
    const { markings, vehicles } = carPark(box, random(3));
    const bays = Math.floor(29 / PARKING.bay);
    expect(markings).toHaveLength(2 * (bays + 1));
    expect(vehicles.length).toBeGreaterThan(0);
    expect(vehicles.length).toBeLessThanOrEqual(2 * bays);
    for (const v of vehicles) {
      expect(v.kind).toBe("car");
      expect(v.x).toBeGreaterThan(10);
      expect(v.x).toBeLessThan(40);
      // In a row of bays, not in the aisle between them.
      expect(v.y < 20 + PARKING.depth || v.y > 36 - PARKING.depth).toBe(true);
    }
    expect(carPark(box, random(3))).toEqual({ markings, vehicles });
  });

  it("draws nothing in a car park too short for a bay", () => {
    expect(carPark([0, 0, 3, 20], random(1))).toEqual({ markings: [], vehicles: [] });
  });

  it("puts a tanker in the first lane of a loading bay", () => {
    const { markings, vehicles } = loadingBay([0, 0, 9.5, 22], random(5));
    expect(markings).toHaveLength(3);
    expect(vehicles[0]!.kind).toBe("tanker");
    for (const v of vehicles) {
      expect(Math.abs(Math.sin(v.heading))).toBeCloseTo(1); // along the long (north) side
      expect(v.y - LOADING.tanker / 2).toBeGreaterThanOrEqual(0);
      expect(v.y + LOADING.tanker / 2).toBeLessThanOrEqual(22);
    }
    expect(loadingBay([0, 0, 9.5, 12], random(5)).vehicles).toEqual([]);
  });
});

describe("the seeded random", () => {
  it("repeats for a seed and stays in [0, 1)", () => {
    const a = random(7);
    const b = random(7);
    const values = Array.from({ length: 1000 }, () => a());
    expect(Array.from({ length: 1000 }, () => b())).toEqual(values);
    expect(Math.min(...values)).toBeGreaterThanOrEqual(0);
    expect(Math.max(...values)).toBeLessThan(1);
  });
});
