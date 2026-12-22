import { obstacles, pointInPolygon } from "@/lib/collision";
import { storeysOf } from "@/lib/stairs";
import type { FurnitureItem, Scene3DData, SceneFloorMesh } from "@/types/architecture";

type P2 = [number, number];
type P3 = [number, number, number];

export interface TourPose {
  eye: P3;
  look: P3;
  fov: number;
  /** What the viewer is looking at, for a caption. */
  caption: string;
}

export interface Tour {
  duration: number;
  pose: (t: number) => TourPose;
  /** Rooms shown from a standpoint of their own because no open way leads there. */
  unreachable: string[];
}

export interface TourOptions {
  outside: boolean;
  inside: boolean;
}

const CELL = 0.1;
const BODY = 0.24;
const EYE = 1.58;
const WALK = 1.25; // m/s
const TURN = (52 * Math.PI) / 180; // rad/s
const STEP = 1 / 30;
const MAX_STOPS = 16;

/** Shortest-way map of one storey. Walls block; furniture and stairs are only avoided. */
class Grid {
  readonly cols: number;
  readonly rows: number;
  readonly cost: Float32Array;
  /** Distance to the nearest wall in metres, up to 2 m. */
  readonly clear: Float32Array;

  constructor(
    scene: Scene3DData,
    floor: number,
    furniture: FurnitureItem[],
    readonly x0: number,
    readonly z0: number,
    x1: number,
    z1: number
  ) {
    this.cols = Math.ceil((x1 - x0) / CELL) + 1;
    this.rows = Math.ceil((z1 - z0) / CELL) + 1;
    const n = this.cols * this.rows;
    this.cost = new Float32Array(n).fill(1);
    this.clear = new Float32Array(n).fill(2);
    const near = (ax: number, az: number, bx: number, bz: number, reach: number, visit: (i: number, x: number, z: number) => void) => {
      const c0 = Math.max(0, Math.floor((Math.min(ax, bx) - reach - x0) / CELL));
      const c1 = Math.min(this.cols - 1, Math.ceil((Math.max(ax, bx) + reach - x0) / CELL));
      const r0 = Math.max(0, Math.floor((Math.min(az, bz) - reach - z0) / CELL));
      const r1 = Math.min(this.rows - 1, Math.ceil((Math.max(az, bz) + reach - z0) / CELL));
      for (let r = r0; r <= r1; r++) for (let c = c0; c <= c1; c++) visit(r * this.cols + c, x0 + c * CELL, z0 + r * CELL);
    };
    for (const [ax, az, bx, bz] of obstacles(scene, floor)) {
      const [dx, dz] = [bx - ax, bz - az];
      const len2 = dx * dx + dz * dz;
      near(ax, az, bx, bz, 1.2, (i, x, z) => {
        const t = len2 < 1e-9 ? 0 : Math.max(0, Math.min(1, ((x - ax) * dx + (z - az) * dz) / len2));
        this.clear[i] = Math.min(this.clear[i], Math.hypot(x - ax - t * dx, z - az - t * dz));
      });
    }
    for (let i = 0; i < n; i++) {
      if (this.clear[i] < BODY) this.cost[i] = Infinity;
      // Walk in the middle of rooms and doorways rather than along the wall
      else if (this.clear[i] < 0.6) this.cost[i] = 1 + 4 * (0.6 - this.clear[i]);
    }
    for (const f of furniture) {
      if (f.dimensions[1] < 0.05 || f.position[1] > 1.2) continue; // rugs and lamps
      const [w, , d] = f.dimensions;
      const reach = Math.hypot(w, d) / 2 + 0.2;
      const [cos, sin] = [Math.cos(f.rotation_y), Math.sin(f.rotation_y)];
      near(f.position[0], f.position[2], f.position[0], f.position[2], reach, (i, x, z) => {
        const [dx, dz] = [x - f.position[0], z - f.position[2]];
        if (Math.abs(dx * cos - dz * sin) < w / 2 + 0.18 && Math.abs(dx * sin + dz * cos) < d / 2 + 0.18) this.cost[i] += 25;
      });
    }
    for (const st of scene.staircases) {
      if (st.floor !== floor && st.floor !== floor - 1) continue;
      const [ax, az, bx, bz] = st.bounds;
      near(ax, az, bx, bz, 0, (i, x, z) => {
        if (st.treads ? st.treads.some((t) => pointInPolygon(x, z, t.outline)) : true) this.cost[i] += 40;
      });
    }
  }

  index([x, z]: P2): number {
    const c = Math.max(0, Math.min(this.cols - 1, Math.round((x - this.x0) / CELL)));
    const r = Math.max(0, Math.min(this.rows - 1, Math.round((z - this.z0) / CELL)));
    return r * this.cols + c;
  }

  point(i: number): P2 {
    return [this.x0 + (i % this.cols) * CELL, this.z0 + Math.floor(i / this.cols) * CELL];
  }

  /** Nearest cell someone can stand on. */
  free(p: P2): number {
    const start = this.index(p);
    if (Number.isFinite(this.cost[start])) return start;
    let best = start;
    let bestD = Infinity;
    for (let i = 0; i < this.cost.length; i++) {
      if (!Number.isFinite(this.cost[i])) continue;
      const [x, z] = this.point(i);
      const d = Math.hypot(x - p[0], z - p[1]);
      if (d < bestD) [bestD, best] = [d, i];
    }
    return best;
  }

  /** Cost of reaching every cell from `start`, with the cell each one was reached from. */
  explore(start: number): { dist: Float64Array; via: Int32Array } {
    const dist = new Float64Array(this.cost.length).fill(Infinity);
    const via = new Int32Array(this.cost.length).fill(-1);
    dist[start] = 0;
    const heap: [number, number][] = [[0, start]];
    const swap = (a: number, b: number) => ([heap[a], heap[b]] = [heap[b], heap[a]]);
    const push = (item: [number, number]) => {
      heap.push(item);
      for (let i = heap.length - 1; i > 0; ) {
        const up = (i - 1) >> 1;
        if (heap[up][0] <= heap[i][0]) break;
        swap(i, up);
        i = up;
      }
    };
    const pop = () => {
      const top = heap[0];
      const last = heap.pop()!;
      if (heap.length) {
        heap[0] = last;
        for (let i = 0; ; ) {
          let small = i;
          for (const k of [2 * i + 1, 2 * i + 2]) if (k < heap.length && heap[k][0] < heap[small][0]) small = k;
          if (small === i) break;
          swap(i, small);
          i = small;
        }
      }
      return top;
    };
    while (heap.length) {
      const [d, i] = pop();
      if (d > dist[i]) continue;
      const c = i % this.cols;
      const r = Math.floor(i / this.cols);
      for (let dr = -1; dr <= 1; dr++)
        for (let dc = -1; dc <= 1; dc++) {
          if (!dr && !dc) continue;
          const [nc, nr] = [c + dc, r + dr];
          if (nc < 0 || nr < 0 || nc >= this.cols || nr >= this.rows) continue;
          const j = nr * this.cols + nc;
          if (!Number.isFinite(this.cost[j])) continue;
          // No squeezing diagonally between two walls
          if (dr && dc && !(Number.isFinite(this.cost[r * this.cols + nc]) && Number.isFinite(this.cost[nr * this.cols + c]))) continue;
          const nd = d + Math.hypot(dr, dc) * CELL * 0.5 * (this.cost[i] + this.cost[j]);
          if (nd < dist[j] - 1e-6) {
            dist[j] = nd;
            via[j] = i;
            push([nd, j]);
          }
        }
    }
    return { dist, via };
  }

  /** Way to a cell, with straight stretches where nothing is in between. */
  route(via: Int32Array, end: number): P2[] {
    const cells: number[] = [];
    for (let i = end; i >= 0; i = via[i]) cells.push(i);
    cells.reverse();
    const open = (a: number, b: number) => {
      const [p, q] = [this.point(a), this.point(b)];
      const steps = Math.ceil(Math.hypot(q[0] - p[0], q[1] - p[1]) / (CELL / 2));
      let worst = 0;
      for (let s = 0; s <= steps; s++) {
        const k = steps ? s / steps : 0;
        worst = Math.max(worst, this.cost[this.index([p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k])]);
      }
      return worst;
    };
    const out = [cells[0]];
    for (let at = 0; at < cells.length - 1; ) {
      let to = at + 1;
      let used = this.cost[cells[to]];
      for (let k = at + 2; k < cells.length && k < at + 60; k++) {
        used = Math.max(used, this.cost[cells[k]]);
        if (open(cells[at], cells[k]) <= Math.max(1.4, used + 0.01)) to = k;
      }
      out.push(cells[to]);
      at = to;
    }
    return out.map((i) => this.point(i));
  }
}

const angleBetween = (a: number, b: number) => Math.atan2(Math.sin(b - a), Math.cos(b - a));

/** Follows a line at walking pace with stops, and turns the head no faster than is comfortable. */
class Walker {
  eye: P3[] = [];
  yaw: number[] = [];
  captions: string[] = [];

  constructor(private heading: number) {}

  private push(eye: P3, yaw: number, caption: string) {
    this.eye.push(eye);
    this.yaw.push(yaw);
    this.captions.push(caption);
    this.heading = yaw;
  }

  stand(eye: P3, yaw: number, caption: string) {
    this.push(eye, yaw, caption);
  }

  turnTo(yaw: number, caption: string) {
    const eye = this.eye[this.eye.length - 1];
    const by = angleBetween(this.heading, yaw);
    const from = this.heading;
    const n = Math.round(Math.abs(by) / TURN / STEP);
    for (let k = 1; k <= n; k++) {
      const s = k / n;
      this.push(eye, from + by * s * s * (3 - 2 * s), caption);
    }
  }

  wait(seconds: number, caption: string) {
    const eye = this.eye[this.eye.length - 1];
    for (let k = 0; k < seconds / STEP; k++) this.push(eye, this.heading, caption);
  }

  walk(path: P3[], captionAt: (p: P3) => string) {
    // Evenly spaced points, rounded where the way bends
    const step = 0.04;
    const fine: P3[] = [path[0]];
    for (let i = 1; i < path.length; i++) {
      const [a, b] = [path[i - 1], path[i]];
      const n = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[2] - a[2]) / step));
      for (let k = 1; k <= n; k++) fine.push([0, 1, 2].map((c) => a[c] + ((b[c] - a[c]) * k) / n) as P3);
    }
    const reach = 7;
    const line = fine.map((_, i): P3 => {
      const w = Math.min(reach, i, fine.length - 1 - i);
      const sum: P3 = [0, 0, 0];
      for (let k = -w; k <= w; k++) for (let c = 0; c < 3; c++) sum[c] += fine[i + k][c];
      return sum.map((v) => v / (2 * w + 1)) as P3;
    });
    if (line.length < 3) return;
    // Look a little ahead, like people do
    const ahead = Math.round(0.8 / step);
    const looks = line.map((p, i) => {
      const q = line[Math.min(line.length - 1, i + ahead)];
      return Math.hypot(q[0] - p[0], q[2] - p[2]) < 0.15 ? NaN : Math.atan2(q[0] - p[0], q[2] - p[2]);
    });
    for (let i = 1; i < looks.length; i++) if (Number.isNaN(looks[i])) looks[i] = looks[i - 1];
    if (Number.isNaN(looks[0])) looks[0] = this.heading;
    if (this.eye.length === 0) this.push(line[0], looks[0], captionAt(line[0]));
    else this.turnTo(looks[0], this.captions[this.captions.length - 1]);

    // Slower in bends, at the start and at the end
    const speed = looks.map((a, i) => {
      const bend = Math.abs(angleBetween(looks[Math.max(0, i - 4)], looks[Math.min(looks.length - 1, i + 4)])) / (8 * step);
      return Math.min(WALK, bend > 0 ? TURN / bend : WALK);
    });
    speed[0] = speed[speed.length - 1] = 0.25;
    for (let i = 1; i < speed.length; i++) speed[i] = Math.min(speed[i], Math.sqrt(speed[i - 1] ** 2 + 2 * 1.1 * step));
    for (let i = speed.length - 2; i >= 0; i--) speed[i] = Math.min(speed[i], Math.sqrt(speed[i + 1] ** 2 + 2 * 1.1 * step));
    for (let s = 0; s < line.length - 1; ) {
      s = Math.min(line.length - 1, s + (speed[Math.floor(s)] * STEP) / step);
      const i = Math.min(line.length - 2, Math.floor(s));
      const f = s - i;
      const eye = [0, 1, 2].map((c) => line[i][c] + (line[i + 1][c] - line[i][c]) * f) as P3;
      this.push(eye, looks[i] + angleBetween(looks[i], looks[i + 1]) * f, captionAt(eye));
    }
  }

  /** Evens out what is left of jerks in the direction of view. */
  finish(): { eye: P3[]; yaw: number[]; captions: string[] } {
    const yaw = [...this.yaw];
    for (let i = 1; i < yaw.length; i++) yaw[i] = yaw[i - 1] + angleBetween(yaw[i - 1], yaw[i]);
    const w = 9;
    const smooth = yaw.map((_, i) => {
      let sum = 0;
      let n = 0;
      for (let k = Math.max(0, i - w); k <= Math.min(yaw.length - 1, i + w); k++) {
        const g = w + 1 - Math.abs(k - i);
        sum += g * yaw[k];
        n += g;
      }
      return sum / n;
    });
    return { eye: this.eye, yaw: smooth, captions: this.captions };
  }
}

/** Direction of the longest free view from a point. */
function longestView(p: P2, segments: [number, number, number, number][]): number {
  let best = 0;
  let far = 0;
  for (let k = 0; k < 48; k++) {
    const yaw = (k / 48) * 2 * Math.PI;
    const [dx, dz] = [Math.sin(yaw), Math.cos(yaw)];
    let hit = 12;
    for (const [ax, az, bx, bz] of segments) {
      const [ex, ez] = [bx - ax, bz - az];
      const den = dx * ez - dz * ex;
      if (Math.abs(den) < 1e-9) continue;
      const t = ((ax - p[0]) * ez - (az - p[1]) * ex) / den;
      const u = ((ax - p[0]) * dz - (az - p[1]) * dx) / den;
      if (t > 0 && u >= 0 && u <= 1) hit = Math.min(hit, t);
    }
    if (hit > far) [far, best] = [hit, yaw];
  }
  return best;
}

/** Exterior door to start from: one that opens into a hall or living room rather than a garage. */
function entrance(scene: Scene3DData, rooms: SceneFloorMesh[]): { outside: P2; door: P2 } | null {
  const roomAt = (x: number, z: number) => rooms.find((r) => pointInPolygon(x, z, r.vertices_2d));
  let best: { score: number; outside: P2; door: P2 } | null = null;
  for (const d of scene.doors) {
    if (d.floor !== 0 || d.style === "garage") continue;
    const [x, , z] = d.position;
    const [nx, nz] = [Math.sin(d.rotation_y), Math.cos(d.rotation_y)];
    for (const s of [-1, 1]) {
      if (roomAt(x + nx * s * 0.7, z + nz * s * 0.7)) continue;
      const room = roomAt(x - nx * s * 0.7, z - nz * s * 0.7);
      if (!room) continue;
      const kind = room.room_type ?? "other";
      const score = (["hallway", "living_room"].includes(kind) ? 2 : ["garage", "bathroom", "balcony"].includes(kind) ? -2 : 0) + d.size[0] / 2;
      if (!best || score > best.score) best = { score, door: [x, z], outside: [x + nx * s * 2.6, z + nz * s * 2.6] };
    }
  }
  return best;
}

/** Tread centres from the bottom to the top of a staircase, at floor height. */
function climb(st: Scene3DData["staircases"][number]): P3[] {
  if (!st.treads?.length) return [];
  return [...st.treads]
    .sort((a, b) => a.y - b.y)
    .map((t) => {
      const xs = t.outline.map((p) => p[0]);
      const zs = t.outline.map((p) => p[1]);
      const mean = (v: number[]) => v.reduce((s, q) => s + q, 0) / v.length;
      return [mean(xs), t.y, mean(zs)];
    });
}

/**
 * Plans a film: once around the house, then in through the front door, through the rooms of every
 * storey and up the stairs. Rooms without an open way are shown from a standpoint inside them.
 */
export function planTour(scene: Scene3DData, furniture: FurnitureItem[], options: TourOptions): Tour | null {
  const storeys = storeysOf(scene);
  const shots: { duration: number; pose: (t: number) => TourPose }[] = [];
  const unreachable: string[] = [];
  const [w, , d] = scene.slab.size;
  const top = Math.max(storeys[storeys.length - 1].base + storeys[storeys.length - 1].wall_height, scene.roof.peak_y ?? 0);

  if (options.outside) {
    const radius = (0.5 * Math.hypot(w, d, top)) / Math.sin(Math.PI / 8);
    const duration = 15;
    shots.push({
      duration,
      pose: (t) => {
        const k = t / duration;
        const s = k * k * (3 - 2 * k);
        const angle = 0.72 + s * 1.85 * Math.PI;
        const height = (0.5 - 0.32 * s) * radius;
        const r = Math.sqrt(Math.max(radius * radius - height * height, 1)) * (1 - 0.1 * s);
        return { eye: [Math.sin(angle) * r, height + 0.6, Math.cos(angle) * r], look: [0, top * 0.42, 0], fov: 45, caption: "" };
      },
    });
  }

  if (options.inside) {
    const margin = 4;
    const [cx, , cz] = scene.slab.position;
    const roomFloorOf = new Map<string, number>();
    for (const r of scene.floors) roomFloorOf.set(r.room_id, Math.min(r.floor, roomFloorOf.get(r.room_id) ?? r.floor));
    const film = (walker: Walker) => {
      const { eye, yaw, captions } = walker.finish();
      if (eye.length < 2) return;
      shots.push({
        duration: (eye.length - 1) * STEP,
        pose: (t) => {
          const at = Math.max(0, Math.min(eye.length - 1.0001, t / STEP));
          const i = Math.floor(at);
          const f = at - i;
          const p = [0, 1, 2].map((c) => eye[i][c] + (eye[i + 1][c] - eye[i][c]) * f) as P3;
          const a = yaw[i] + (yaw[i + 1] - yaw[i]) * f;
          return { eye: p, look: [p[0] + Math.sin(a), p[1] - 0.09, p[2] + Math.cos(a)], fov: 68, caption: captions[i] };
        },
      });
    };

    const door = entrance(scene, scene.floors.filter((r) => r.floor === 0));
    let walker: Walker | null = null;
    let at: P2 | null = door?.outside ?? null;
    let stops = 0;
    const extras: Walker[] = [];
    for (const storey of storeys) {
      const f = storey.floor;
      const grid = new Grid(
        scene, f, furniture.filter((i) => (roomFloorOf.get(i.room_id) ?? 0) === f),
        cx - w / 2 - margin, cz - d / 2 - margin, cx + w / 2 + margin, cz + d / 2 + margin
      );
      const segments = obstacles(scene, f);
      const rooms = scene.floors.filter((r) => r.floor === f);
      const captionAt = (p: P3) => rooms.find((r) => pointInPolygon(p[0], p[2], r.vertices_2d))?.name ?? "";
      const lift = (p: P2): P3 => [p[0], storey.base + EYE, p[1]];

      // Best place to stand in each room: clear of walls and furniture, near the middle
      const goals = rooms
        .filter((r) => (r.area_sqm ?? 0) >= 2.5)
        .map((room) => {
          const xs = room.vertices_2d.map((p) => p[0]);
          const zs = room.vertices_2d.map((p) => p[1]);
          const mid: P2 = [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...zs) + Math.max(...zs)) / 2];
          let cell = -1;
          let bestScore = -Infinity;
          for (let i = 0; i < grid.cost.length; i++) {
            if (!Number.isFinite(grid.cost[i]) || grid.cost[i] >= 25) continue;
            const [x, z] = grid.point(i);
            if (!pointInPolygon(x, z, room.vertices_2d)) continue;
            const score = Math.min(grid.clear[i], 1.1) - 0.3 * Math.hypot(x - mid[0], z - mid[1]);
            if (score > bestScore) [bestScore, cell] = [score, i];
          }
          return { room, cell };
        })
        .filter((g) => g.cell >= 0);
      if (!goals.length) continue;

      /** Shows every room that can be walked to from `here`, nearest first, and returns the rest. */
      const visit = (guide: Walker, from: number, rooms: typeof goals, lead: P3[]): { here: number; left: typeof goals } => {
        let here = from;
        let left = rooms;
        while (left.length) {
          const { dist, via } = grid.explore(here);
          const next = left.reduce((a, b) => (dist[b.cell] < dist[a.cell] ? b : a));
          if (!Number.isFinite(dist[next.cell])) break;
          left = left.filter((g) => g !== next);
          if (++stops > MAX_STOPS) continue;
          const name = next.room.name ?? "";
          const view = longestView(grid.point(next.cell), segments);
          const path = [...lead.splice(0), ...grid.route(via, next.cell).map(lift)];
          if (path.length > 1) guide.walk(path, captionAt);
          else if (!guide.eye.length) guide.stand(path[0], view - 0.7, name);
          here = next.cell;
          if (next.room.room_type === "hallway" || (next.room.area_sqm ?? 0) < 4) continue;
          // Look around towards the long side of the room
          const side = angleBetween(guide.yaw[guide.yaw.length - 1], view) >= 0 ? 1 : -1;
          guide.turnTo(view - side * 0.7, name);
          guide.wait(0.4, name);
          guide.turnTo(view + side * 0.7, name);
          guide.wait(0.5, name);
        }
        return { here, left };
      };
      const largest = (of: typeof goals) => of.reduce((a, b) => ((b.room.area_sqm ?? 0) > (a.room.area_sqm ?? 0) ? b : a));

      const start = at === null ? largest(goals).cell : grid.free(at);
      if (at === null && walker) {
        film(walker);
        walker = null;
      }
      walker ??= new Walker(0);
      const seen = walker.eye.length;
      let { here, left } = visit(walker, start, goals, seen ? [walker.eye[seen - 1]] : []);
      if (left.length === goals.length && seen === 0) {
        // The front door leads nowhere we know of, so begin inside
        ({ here, left } = visit(walker, largest(goals).cell, goals, []));
      }
      // Rooms without an open way get shots of their own at the end
      while (left.length) {
        const first = largest(left);
        const apart = new Walker(0);
        const before = left;
        left = visit(apart, first.cell, left, []).left;
        for (const g of before) if (!left.includes(g)) unreachable.push(g.room.name ?? "Room");
        extras.push(apart);
      }
      at = null;
      const stairs = f < storeys.length - 1 ? scene.staircases.find((st) => st.floor === f && climb(st).length > 2) : undefined;
      if (stairs) {
        const line = climb(stairs);
        const [a, b] = line;
        const run = Math.hypot(b[0] - a[0], b[2] - a[2]) || 1;
        const foot: P2 = [a[0] - ((b[0] - a[0]) / run) * 0.6, a[2] - ((b[2] - a[2]) / run) * 0.6];
        const { dist, via } = grid.explore(here);
        const cell = grid.free(foot);
        if (Number.isFinite(dist[cell])) {
          const up = line.map(([x, y, z]): P3 => [x, y + EYE, z]);
          walker.walk([...grid.route(via, cell).map(lift), ...up], (p) => (p[1] > storey.base + EYE + 0.3 ? "Stairs" : captionAt(p)));
          const last = line[line.length - 1];
          at = [last[0], last[2]];
        }
      }
    }
    if (walker) film(walker);
    extras.forEach(film);
  }

  if (!shots.length) return null;
  const duration = shots.reduce((s, q) => s + q.duration, 0);
  return {
    duration,
    unreachable,
    pose: (t) => {
      let rest = Math.max(0, Math.min(duration, t));
      for (const [i, shot] of shots.entries()) {
        if (rest < shot.duration || i === shots.length - 1) return shot.pose(Math.min(rest, shot.duration));
        rest -= shot.duration;
      }
      return shots[0].pose(0);
    },
  };
}
