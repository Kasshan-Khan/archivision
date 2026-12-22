import type { ArchitecturalConfig, FloorPlan, IARModel, ScaleInfo } from "@/types/architecture";

/**
 * All floors share one frame in metres, that of the ground-floor drawing. A floor with its own
 * drawing is edited in that drawing's frame (building = drawing + offset), so the 2D editor can
 * treat every floor as if it were the only one.
 */
const KINDS = ["walls", "doors", "windows", "rooms", "staircases", "columns", "dimensions"] as const;
type Kind = (typeof KINDS)[number];
type AnyElement = IARModel[Kind][number];
type Point = [number, number];

export const MAX_FLOORS = 10;
export const floorLabel = (floor: number) => (floor === 0 ? "Floor 1 (ground)" : `Floor ${floor + 1}`);

const WARNING_PREFIX = /^Floor (\d+): /;

export const floorPlan = (iar: IARModel, floor: number): FloorPlan | undefined =>
  iar.floor_plans?.find((p) => p.floor === floor);

/** False for upper floors that repeat the ground floor. */
export const hasOwnLayout = (iar: IARModel, floor: number): boolean =>
  floor === 0 ||
  Boolean(floorPlan(iar, floor)) ||
  iar.walls.some((w) => w.floor === floor) ||
  iar.rooms.some((r) => r.floor === floor);

/** The drawing a floor is edited on. Copies of the ground floor use the ground floor's drawing. */
export function sheetOf(iar: IARModel, floor: number): { scale: ScaleInfo; imageSize: Point; offset: Point } {
  const plan = floorPlan(iar, floor);
  return plan
    ? { scale: plan.scale, imageSize: plan.image_size, offset: plan.offset }
    : { scale: iar.scale, imageSize: iar.image_size, offset: [0, 0] };
}

/** Wall height of a storey. */
export const storeyWallHeight = (cfg: ArchitecturalConfig, floor: number): number =>
  cfg.floor_wall_heights?.[String(floor)] ?? cfg.wall_height;

const round = (v: number) => Math.round(v * 1e5) / 1e5;

function shifted<T extends AnyElement>(e: T, dx: number, dy: number): T {
  if (dx === 0 && dy === 0) return e;
  const move = (p: Point): Point => [round(p[0] + dx), round(p[1] + dy)];
  if ("start" in e) return { ...e, start: move(e.start), end: move(e.end) };
  if ("polygon" in e) return { ...e, polygon: e.polygon.map(move) };
  if ("position" in e) return { ...e, position: move(e.position) };
  return e;
}

// Local lists keep their identity while the building's list is unchanged, and moved elements
// remember their original, so untouched elements never pick up rounding differences.
const localLists = new WeakMap<object, Map<string, AnyElement[]>>();
const originals = new WeakMap<AnyElement, AnyElement>();

function localList(items: AnyElement[], floor: number, [ox, oy]: Point): AnyElement[] {
  const key = `${floor}|${ox}|${oy}`;
  let byKey = localLists.get(items);
  if (!byKey) localLists.set(items, (byKey = new Map()));
  let list = byKey.get(key);
  if (!list) {
    list = items
      .filter((e) => (e.floor ?? 0) === floor)
      .map((e) => {
        const local = shifted(e, -ox, -oy);
        if (local !== e) originals.set(local, e);
        return local;
      });
    byKey.set(key, list);
  }
  return list;
}

/** One floor of the building, in the frame of its own drawing. */
export function localizeFloor(iar: IARModel, floor: number): IARModel {
  const { scale, imageSize, offset } = sheetOf(iar, floor);
  const lists = Object.fromEntries(KINDS.map((k) => [k, localList(iar[k], floor, offset)]));
  const warnings = iar.warnings
    .filter((w) => Number(WARNING_PREFIX.exec(w)?.[1] ?? 1) === floor + 1)
    .map((w) => w.replace(WARNING_PREFIX, ""));
  return { ...iar, ...lists, scale, image_size: imageSize, warnings } as IARModel;
}

/** Puts an edited floor back into the building. */
export function mergeFloor(building: IARModel, local: IARModel, floor: number): IARModel {
  const { offset } = sheetOf(building, floor);
  const next: Record<string, unknown> = {};
  for (const kind of KINDS) {
    const items = building[kind] as AnyElement[];
    if (local[kind] === (localList(items, floor, offset) as unknown)) continue;
    next[kind] = [
      ...items.filter((e) => (e.floor ?? 0) !== floor),
      ...(local[kind] as AnyElement[]).map((e) => originals.get(e) ?? shifted(e, offset[0], offset[1])),
    ];
  }
  return { ...building, ...next } as IARModel;
}

/** Moves a floor, together with its drawing, relative to the rest of the building. */
export function moveFloor(iar: IARModel, floor: number, dx: number, dy: number): IARModel {
  const lists = Object.fromEntries(
    KINDS.map((k) => [k, (iar[k] as AnyElement[]).map((e) => ((e.floor ?? 0) === floor ? shifted(e, dx, dy) : e))])
  );
  return {
    ...iar,
    ...lists,
    floor_plans: iar.floor_plans.map((p) =>
      p.floor === floor
        ? { ...p, offset: [round(p.offset[0] + dx), round(p.offset[1] + dy)] as Point, offset_source: "user" as const }
        : p
    ),
  } as IARModel;
}

/** Turns a floor that repeats the ground floor into a copy that can be edited on its own. */
export function copyGroundFloor(iar: IARModel, floor: number): IARModel {
  const id = (old: string) => `f${floor}c_${old}`;
  const lists = Object.fromEntries(
    KINDS.filter((k) => k !== "dimensions").map((k) => {
      const items = iar[k] as AnyElement[];
      const copies = items
        .filter((e) => (e.floor ?? 0) === 0)
        .map((e) => ({ ...e, id: id(e.id), floor, ...("wall_id" in e ? { wall_id: id(e.wall_id) } : {}) }));
      return [k, [...items, ...copies]];
    })
  );
  return { ...iar, ...lists } as IARModel;
}
