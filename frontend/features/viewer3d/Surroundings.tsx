"use client";

import React, { useEffect, useMemo } from "react";
import { useThree } from "@react-three/fiber";
import * as THREE from "three";

export type Backdrop = "dark" | "sky" | "white";

const mix = (a: string, b: string, t: number) => new THREE.Color(a).lerp(new THREE.Color(b), Math.max(0, Math.min(1, t)));

/** Clear sky as a panorama, brighter around the sun and warmer when the sun is low. */
function makeSky(sun: [number, number, number], warm: number, night: number): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 1024;
  canvas.height = 512;
  const ctx = canvas.getContext("2d")!;
  const dim = (c: THREE.Color) => `#${c.multiplyScalar(1 - 0.85 * night).getHexString()}`;
  const g = ctx.createLinearGradient(0, 0, 0, 512);
  g.addColorStop(0, dim(mix("#5c8fc9", "#6f86ad", warm)));
  g.addColorStop(0.3, dim(mix("#8fb6de", "#a9acc0", warm)));
  g.addColorStop(0.47, dim(mix("#cfe0ee", "#f0cfae", warm)));
  g.addColorStop(0.5, dim(mix("#dde7ee", "#f3d2b0", warm)));
  g.addColorStop(1, dim(mix("#b9bfb4", "#b5a593", warm)));
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 1024, 512);

  const [x, y, z] = new THREE.Vector3(...sun).normalize().toArray();
  if (y > -0.05) {
    // Same mapping as three.js equirectangular backgrounds
    const u = (Math.atan2(z, x) / (2 * Math.PI) + 0.5) * 1024;
    const v = (0.5 - Math.asin(y) / Math.PI) * 512;
    for (const shift of [-1024, 0, 1024]) {
      const glow = ctx.createRadialGradient(u + shift, v, 0, u + shift, v, 210);
      glow.addColorStop(0, `rgba(255, ${Math.round(250 - 40 * warm)}, ${Math.round(232 - 90 * warm)}, 0.9)`);
      glow.addColorStop(0.08, `rgba(255, ${Math.round(246 - 40 * warm)}, ${Math.round(222 - 90 * warm)}, 0.45)`);
      glow.addColorStop(1, "rgba(255, 240, 215, 0)");
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, 1024, 512);
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.mapping = THREE.EquirectangularReflectionMapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/** Short grass: soft patches and fine blades, repeating without a visible seam. */
function makeLawn(): THREE.CanvasTexture {
  const size = 512;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "#5d6f45";
  ctx.fillRect(0, 0, size, size);
  let seed = 7;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 60; i++) {
    const [x, y, r] = [rnd() * size, rnd() * size, 40 + rnd() * 90];
    const tone = rnd() < 0.5 ? "70, 92, 50" : "122, 132, 86";
    for (const dx of [-size, 0, size])
      for (const dy of [-size, 0, size]) {
        const g = ctx.createRadialGradient(x + dx, y + dy, 0, x + dx, y + dy, r);
        g.addColorStop(0, `rgba(${tone}, 0.16)`);
        g.addColorStop(1, `rgba(${tone}, 0)`);
        ctx.fillStyle = g;
        ctx.fillRect(x + dx - r, y + dy - r, 2 * r, 2 * r);
      }
  }
  for (let i = 0; i < 9000; i++) {
    const v = Math.round(62 + rnd() * 72);
    ctx.fillStyle = `rgba(${v - 6}, ${v + 14}, ${v - 40}, 0.35)`;
    ctx.fillRect(rnd() * size, rnd() * size, 1, 2 + rnd() * 3);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}

const GROUND_RADIUS = 700;

/** Sky and lawn, or a plain white page that only catches the shadow of the house. */
export default function Surroundings({
  backdrop,
  sun,
  evening,
  groundY,
}: {
  backdrop: Exclude<Backdrop, "dark">;
  /** Direction towards the sun. */
  sun: [number, number, number];
  evening: boolean;
  groundY: number;
}) {
  const scene = useThree((s) => s.scene);
  const elevation = Math.asin(Math.max(-1, Math.min(1, sun[1] / Math.max(1e-6, Math.hypot(...sun))))) * (180 / Math.PI);
  const warm = evening ? 0.8 : Math.max(0, Math.min(1, (14 - elevation) / 14));
  const night = Math.max(0, Math.min(1, -elevation / 8));
  const [sx, sy, sz] = sun;

  useEffect(() => {
    const before = { background: scene.background, fog: scene.fog };
    let sky: THREE.CanvasTexture | null = null;
    if (backdrop === "sky") {
      sky = makeSky([sx, sy, sz], warm, night);
      scene.background = sky;
      const horizon = mix("#dde7ee", "#f3d2b0", warm).multiplyScalar(1 - 0.85 * night);
      scene.fog = new THREE.FogExp2(horizon.getHex(), 0.0045);
    } else {
      scene.background = new THREE.Color("#ffffff");
      scene.fog = null;
    }
    const own = { background: scene.background, fog: scene.fog };
    return () => {
      // The next background may be in place already, so only take away what was set here
      if (scene.background === own.background) scene.background = before.background;
      if (scene.fog === own.fog) scene.fog = before.fog;
      sky?.dispose();
    };
  }, [scene, backdrop, sx, sy, sz, warm, night]);

  const material = useMemo(() => {
    if (backdrop === "white") return new THREE.ShadowMaterial({ opacity: 0.28 });
    const map = makeLawn();
    map.repeat.set((2 * GROUND_RADIUS) / 6, (2 * GROUND_RADIUS) / 6);
    return new THREE.MeshStandardMaterial({ map, roughness: 1 });
  }, [backdrop]);
  useEffect(
    () => () => {
      (material as THREE.MeshStandardMaterial).map?.dispose();
      material.dispose();
    },
    [material]
  );

  return (
    <mesh position={[0, groundY, 0]} rotation={[-Math.PI / 2, 0, 0]} material={material} receiveShadow>
      <circleGeometry args={[GROUND_RADIUS, 64]} />
    </mesh>
  );
}
