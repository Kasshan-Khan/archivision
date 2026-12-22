import type { StaircaseElement } from "@/types/architecture";

/**
 * Plan geometry of stairs for the 2D editor. It mirrors backend/app/geometry/stairs.py, which
 * builds the 3D flights; keep the two in step.
 */
type Pt = [number, number];
type Quad = [Pt, Pt, Pt, Pt];

const UP: Record<StaircaseElement["direction"], Pt> = { north: [0, -1], south: [0, 1], east: [1, 0], west: [-1, 0] };
const STEPS_PER_TURN = 14;
const POLE = 0.07;

/** Smallest rectangle that gives usable flights, in metres. */
export const MIN_STAIR_SIZE: Record<StaircaseElement["shape"], [number, number]> = {
  straight: [0.6, 1.2],
  l_shaped: [1.6, 1.6],
  u_shaped: [1.3, 1.6],
  spiral: [1.2, 1.2],
};

export function stairBounds(s: Pick<StaircaseElement, "polygon">) {
  const xs = s.polygon.map((p) => p[0]);
  const ys = s.polygon.map((p) => p[1]);
  return { x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) };
}

function sides(s: StaircaseElement) {
  const { x0, y0, x1, y1 } = stairBounds(s);
  const vertical = s.direction === "north" || s.direction === "south";
  return vertical ? { across: x1 - x0, along: y1 - y0 } : { across: y1 - y0, along: x1 - x0 };
}

/** Clear width of the flights, in metres. */
export function flightWidth(s: StaircaseElement): number {
  const { across, along } = sides(s);
  if (s.shape === "u_shaped") return (across - Math.min(0.1, across * 0.05)) / 2;
  if (s.shape === "l_shaped") return Math.min(1.2, 0.45 * Math.min(across, along));
  if (s.shape === "spiral") return Math.min(across, along) / 2 - POLE;
  return across;
}

const mix = (a: Pt, b: Pt): Pt => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];

function flights(s: StaircaseElement): Quad[][] {
  const { x0, y0, x1, y1 } = stairBounds(s);
  const { across: w, along: d } = sides(s);
  const n = s.steps;
  const fw = flightWidth(s);
  const ahead = (u0: number, u1: number, v0: number, v1: number, count: number): Quad[] =>
    Array.from({ length: count }, (_, k) => {
      const [a, b] = [v0 + ((v1 - v0) * k) / count, v0 + ((v1 - v0) * (k + 1)) / count];
      return [[u0, a], [u1, a], [u1, b], [u0, b]];
    });

  let local: Quad[][];
  if (s.shape === "u_shaped" && n >= 4) {
    const landing = Math.min(Math.max(fw, 0.6), d * 0.5);
    const first = Math.ceil((n - 1) / 2);
    const back = ahead(0, 1, 0, d - landing, n - 1 - first)
      .map(([[, a], , , [, b]]): Quad => [[w, b], [w - fw, b], [w - fw, a], [w, a]])
      .reverse();
    local = [ahead(0, fw, 0, d - landing, first), ahead(0, w, d - landing, d, 1), back];
  } else if (s.shape === "l_shaped" && n >= 4) {
    const run1 = d - fw;
    const run2 = w - fw;
    const first = Math.min(n - 2, Math.max(1, Math.round(((n - 1) * run1) / Math.max(run1 + run2, 1e-6))));
    const count = n - 1 - first;
    const turned = Array.from({ length: count }, (_, k): Quad => {
      const [a, b] = [fw + (run2 * k) / count, fw + (run2 * (k + 1)) / count];
      return [[a, d], [a, d - fw], [b, d - fw], [b, d]];
    });
    local = [ahead(0, fw, 0, run1, first), ahead(0, fw, run1, d, 1), turned];
  } else {
    local = [ahead(0, w, 0, d, n)];
  }
  if (s.turn === "left" && s.shape !== "straight") {
    const flip = ([u, v]: Pt): Pt => [w - u, v];
    local = local.map((f) => f.map(([a, b, c, e]): Quad => [flip(b), flip(a), flip(e), flip(c)]));
  }
  const [dx, dy] = UP[s.direction];
  const ox = (x0 + x1) / 2 - (dx * d) / 2 + (dy * w) / 2;
  const oy = (y0 + y1) / 2 - (dy * d) / 2 - (dx * w) / 2;
  const place = ([u, v]: Pt): Pt => [ox + dx * v - dy * u, oy + dy * v + dx * u];
  return local.map((f) => f.map((q) => q.map(place) as Quad));
}

/** Outlines of the steps and the walking line, which ends where the stairs arrive. */
export function stairSymbol(s: StaircaseElement): { treads: Pt[][]; walk: Pt[] } {
  if (s.shape === "spiral") {
    const { x0, y0, x1, y1 } = stairBounds(s);
    const [cx, cy] = [(x0 + x1) / 2, (y0 + y1) / 2];
    const r = Math.min(x1 - x0, y1 - y0) / 2;
    const step = ((2 * Math.PI) / STEPS_PER_TURN) * (s.turn === "left" ? -1 : 1);
    const [dx, dy] = UP[s.direction];
    const last = Math.atan2(dy, dx) + step / 2;
    const at = (t: number, q: number): Pt => [cx + q * Math.cos(t), cy + q * Math.sin(t)];
    const treads = Array.from({ length: s.steps }, (_, k) => {
      const a = last - step * (s.steps - k);
      const arc = [0, 1, 2, 3].map((i) => a + (step * i) / 3);
      return [...arc.map((t) => at(t, r)), ...arc.reverse().map((t) => at(t, POLE * 0.7))];
    });
    return { treads, walk: Array.from({ length: s.steps + 1 }, (_, k) => at(last - step * (s.steps - k), 0.65 * r)) };
  }
  const all = flights(s);
  const walk: Pt[] = [];
  for (const f of all.length === 3 ? [all[0], all[2]] : all) {
    const start = mix(f[0][0], f[0][1]);
    const end = mix(f[f.length - 1][2], f[f.length - 1][3]);
    if (all.length < 3) return { treads: all.flat(), walk: [start, end] };
    // Turn in the middle of the landing
    const [p, , , q] = all[1][0];
    const half = Math.hypot(q[0] - p[0], q[1] - p[1]) / 2 / Math.max(Math.hypot(end[0] - start[0], end[1] - start[1]), 1e-6);
    const step: Pt = [(end[0] - start[0]) * half, (end[1] - start[1]) * half];
    if (walk.length) walk.push([start[0] - step[0], start[1] - step[1]], start, end);
    else walk.push(start, end, [end[0] + step[0], end[1] + step[1]]);
  }
  return { treads: all.flat(), walk };
}
