import type { Scene3DData, SceneWallMesh } from "@/types/architecture";

/** Plan-view segment x1, z1, x2, z2 in scene metres. */
export type Segment = [number, number, number, number];

/** Outlines of everything a person bumps into on a storey. Lintels are above head height. */
export function wallSegments(walls: SceneWallMesh[], floor: number): Segment[] {
  const out = new Map<string, Segment>();
  for (const wall of walls) {
    if (wall.floor !== floor || wall.kind === "lintel" || !wall.vertices || !wall.indices) continue;
    const v = wall.vertices;
    for (let k = 0; k < wall.indices.length; k += 3) {
      const p = [0, 1, 2].map((i) => {
        const at = wall.indices![k + i] * 3;
        return [v[at], v[at + 2]] as const;
      });
      // Vertical faces collapse to a line when seen from above
      const area = (p[1][0] - p[0][0]) * (p[2][1] - p[0][1]) - (p[2][0] - p[0][0]) * (p[1][1] - p[0][1]);
      if (Math.abs(area) > 1e-6) continue;
      let best: Segment | null = null;
      let bestLen = 1e-4;
      for (const [a, b] of [[0, 1], [1, 2], [0, 2]]) {
        const len = Math.hypot(p[b][0] - p[a][0], p[b][1] - p[a][1]);
        if (len > bestLen) {
          bestLen = len;
          best = [p[a][0], p[a][1], p[b][0], p[b][1]];
        }
      }
      if (best) {
        const ends = [`${best[0].toFixed(3)},${best[1].toFixed(3)}`, `${best[2].toFixed(3)},${best[3].toFixed(3)}`];
        out.set(ends.sort().join("|"), best);
      }
    }
  }
  return [...out.values()];
}

/** Walls, columns and railings of a storey. */
export function obstacles(scene: Scene3DData, floor: number): Segment[] {
  const columns = (scene.columns ?? []).map(
    ({ id, floor: level, vertices, indices }): SceneWallMesh => ({ id, floor: level, vertices, indices, is_exterior: false })
  );
  return [
    ...wallSegments([...scene.walls, ...columns], floor),
    ...(scene.railings ?? []).filter((r) => r.floor === floor).flatMap((r) => r.segments),
  ];
}

/** Moves a circle out of any wall it overlaps, which lets a person slide along walls. */
export function resolveCircle(x: number, z: number, radius: number, segments: Segment[]): [number, number] {
  for (let pass = 0; pass < 4; pass++) {
    let moved = false;
    for (const [x1, z1, x2, z2] of segments) {
      const dx = x2 - x1;
      const dz = z2 - z1;
      const t = Math.max(0, Math.min(1, ((x - x1) * dx + (z - z1) * dz) / (dx * dx + dz * dz)));
      const ox = x - (x1 + t * dx);
      const oz = z - (z1 + t * dz);
      const d = Math.hypot(ox, oz);
      if (d < radius - 1e-6 && d > 1e-9) {
        x += (ox / d) * (radius - d);
        z += (oz / d) * (radius - d);
        moved = true;
      }
    }
    if (!moved) break;
  }
  return [x, z];
}

export function pointInPolygon(x: number, z: number, poly: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, zi] = poly[i];
    const [xj, zj] = poly[j];
    if (zi > z !== zj > z && x < ((xj - xi) * (z - zi)) / (zj - zi) + xi) inside = !inside;
  }
  return inside;
}
