import { pointInPolygon } from "@/lib/collision";
import type { Scene3DData, SceneStairMesh, SceneStorey } from "@/types/architecture";

/** Highest step a person takes without stairs, in metres. Taller edges block the way. */
export const MAX_STEP = 0.6;

/** Levels and heights of the storeys. Models from older versions have equal storeys. */
export function storeysOf(scene: Scene3DData): SceneStorey[] {
  if (scene.storeys?.length) return scene.storeys;
  return Array.from({ length: scene.num_floors }, (_, floor) => ({
    floor,
    base: floor * (scene.wall_height + scene.floor_thickness),
    wall_height: scene.wall_height,
    ceiling_height: scene.wall_height - 0.2,
  }));
}

/** Heights of the steps above or below a point. Spiral stairs can pass over it twice. */
function stepsAt(st: SceneStairMesh, x: number, z: number): number[] {
  const [x0, z0, x1, z1] = st.bounds;
  if (x < x0 || x > x1 || z < z0 || z > z1) return [];
  if (st.treads) return st.treads.filter((t) => pointInPolygon(x, z, t.outline)).map((t) => t.y);
  const tx = (x - x0) / Math.max(x1 - x0, 1e-6);
  const tz = (z - z0) / Math.max(z1 - z0, 1e-6);
  return [st.y_base + ({ east: tx, west: 1 - tx, south: tz, north: 1 - tz }[st.direction] ?? tz) * st.height];
}

/**
 * Height of the surface nearest to someone's feet: a storey's floor or a flight of stairs.
 * There is no floor inside a stairwell, neither under the flight nor in the opening above it.
 */
export function groundHeight(x: number, z: number, feet: number, stairs: SceneStairMesh[], storeys: SceneStorey[]): number {
  const heights: number[] = [];
  const noFloor = new Set<number>();
  for (const st of stairs) {
    const steps = stepsAt(st, x, z);
    if (!steps.length) continue;
    heights.push(...steps);
    noFloor.add(st.floor);
    noFloor.add(st.floor + 1);
  }
  for (const s of storeys) if (!noFloor.has(s.floor)) heights.push(s.base);
  if (!heights.length) return feet;
  return heights.reduce((best, h) => (Math.abs(h - feet) < Math.abs(best - feet) ? h : best));
}

/** Storey whose walls surround someone at this height; it changes halfway up the stairs. */
export function storeyAt(feet: number, storeys: SceneStorey[]): number {
  let best = 0;
  storeys.forEach((s, i) => {
    if (Math.abs(s.base - feet) < Math.abs(storeys[best].base - feet)) best = i;
  });
  return best;
}
