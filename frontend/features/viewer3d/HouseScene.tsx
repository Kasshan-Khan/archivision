"use client";

import React, { useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame, useThree, type RootState } from "@react-three/fiber";
import { Environment, Grid, Lightformer, OrbitControls, OrthographicCamera, PerspectiveCamera } from "@react-three/drei";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import FurnitureMesh from "@/features/viewer3d/FurnitureMesh";
import RoomLabel from "@/features/viewer3d/RoomLabel";
import Surroundings from "@/features/viewer3d/Surroundings";
import type { CameraLink } from "@/lib/cameraLink";
import { obstacles, resolveCircle, type Segment } from "@/lib/collision";
import { MAX_STEP, groundHeight, storeyAt, storeysOf } from "@/lib/stairs";
import { applyPose } from "@/lib/recordTour";
import { sunPosition } from "@/lib/sun";
import type { Tour, TourPose } from "@/lib/tour";
import { formatArea } from "@/lib/units";
import type { View3DSettings } from "@/stores/useProjectStore";
import type {
  ModelCustomization,
  Scene3DData,
  SceneFloorMesh,
  SceneOpeningMesh,
  SceneSolid,
  SceneStairMesh,
  SceneStorey,
  SceneWallMesh,
  Units,
} from "@/types/architecture";

const EYE_HEIGHT = 1.6;
const BODY_RADIUS = 0.22;

/* ------------------------------------------------------------------ */
/* Textures                                                            */
/* ------------------------------------------------------------------ */

/** Access to the live 3D scene for rendering images and films. */
export interface Studio {
  get: () => RootState;
}

export interface TourPlayback {
  tour: Tour;
  /** False while the tour is only prepared, for recording. */
  playing: boolean;
  onPose?: (pose: TourPose) => void;
  onEnd?: () => void;
}

/** Procedural floor texture. UVs are 0.25 per metre and repeat is 4, so one texture tile = 1 m. */
function makeFloorTexture(kind: string, baseHex: string): THREE.CanvasTexture | null {
  if (typeof document === "undefined") return null;
  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  ctx.fillStyle = baseHex;
  ctx.fillRect(0, 0, 256, 256);

  if (kind === "hardwood") {
    // 1 m tile: 6 planks of ~16.7 cm, staggered butt joints
    const plank = 256 / 6;
    for (let i = 0; i < 6; i++) {
      const y = i * plank;
      ctx.fillStyle = `rgba(0,0,0,${0.03 + ((i * 37) % 5) * 0.015})`;
      ctx.fillRect(0, y, 256, plank);
      ctx.strokeStyle = "rgba(0,0,0,0.28)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(256, y);
      const off = ((i * 97) % 200) + 28;
      ctx.moveTo(off, y);
      ctx.lineTo(off, y + plank);
      ctx.stroke();
    }
  } else if (kind === "tile") {
    // 50 cm tiles
    ctx.strokeStyle = "rgba(255,255,255,0.35)";
    ctx.lineWidth = 3;
    for (let i = 0; i <= 256; i += 128) {
      ctx.beginPath();
      ctx.moveTo(i, 0);
      ctx.lineTo(i, 256);
      ctx.moveTo(0, i);
      ctx.lineTo(256, i);
      ctx.stroke();
    }
  } else if (kind === "marble") {
    ctx.strokeStyle = "rgba(255,255,255,0.25)";
    ctx.lineWidth = 1.5;
    for (let i = 0; i < 7; i++) {
      ctx.beginPath();
      ctx.moveTo(0, i * 40);
      ctx.bezierCurveTo(80, i * 40 + 25, 170, i * 40 - 20, 256, i * 40 + 15);
      ctx.stroke();
    }
    ctx.strokeStyle = "rgba(0,0,0,0.12)";
    ctx.lineWidth = 2;
    ctx.strokeRect(0, 0, 256, 256);
  } else if (kind === "carpet") {
    ctx.fillStyle = "rgba(255,255,255,0.05)";
    for (let x = 0; x < 256; x += 4) {
      for (let y = 0; y < 256; y += 4) {
        if ((x + y) % 8 === 0) ctx.fillRect(x, y, 2, 2);
      }
    }
  } else if (kind === "concrete") {
    for (let i = 0; i < 1400; i++) {
      ctx.fillStyle = `rgba(0,0,0,${Math.random() * 0.06})`;
      ctx.fillRect(Math.random() * 256, Math.random() * 256, 2, 2);
    }
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(4, 4);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

/**
 * Greyscale wall/roof texture, tinted by the material colour. Covers 1 m x 1 m, matching the
 * metre-based UVs made in buildGeometry.
 */
function makeSurfaceTexture(kind: "brick" | "wood_panel" | "concrete" | "roof"): THREE.CanvasTexture | null {
  if (typeof document === "undefined") return null;
  const S = 512;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = S;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  // Fixed seed, so the pattern does not change between renders
  let seed = 7;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const grey = (v: number) => `rgb(${v},${v},${v})`;
  if (kind === "brick") {
    ctx.fillStyle = grey(168);
    ctx.fillRect(0, 0, S, S);
    const rows = 12;
    const cols = 4;
    for (let r = 0; r < rows; r++) {
      const shades = Array.from({ length: cols }, () => 205 + rnd() * 50);
      for (let c = 0; c <= cols; c++) {
        ctx.fillStyle = grey(Math.round(shades[c % cols]));
        ctx.fillRect(((c - (r % 2) / 2) * S) / cols + 3, (r * S) / rows + 3, S / cols - 6, S / rows - 6);
      }
    }
  } else if (kind === "wood_panel") {
    for (let i = 0; i < 8; i++) {
      ctx.fillStyle = grey(Math.round(222 + rnd() * 33));
      ctx.fillRect((i * S) / 8, 0, S / 8, S);
      ctx.fillStyle = "rgba(0,0,0,0.05)";
      for (let k = 0; k < 7; k++) ctx.fillRect((i * S) / 8 + rnd() * (S / 8), 0, 2, S);
      ctx.fillStyle = "rgba(0,0,0,0.35)";
      ctx.fillRect((i * S) / 8, 0, 3, S);
    }
  } else if (kind === "roof") {
    for (let r = 0; r < 4; r++) {
      for (let c = 0; c < 4; c++) {
        ctx.fillStyle = grey(Math.round(215 + rnd() * 40));
        ctx.fillRect((c * S) / 4, (r * S) / 4, S / 4, S / 4);
        ctx.fillStyle = "rgba(0,0,0,0.3)";
        ctx.fillRect((c * S) / 4, (r * S) / 4, 3, S / 4);
      }
      ctx.fillStyle = "rgba(0,0,0,0.45)";
      ctx.fillRect(0, (r * S) / 4, S, 8);
    }
  } else {
    ctx.fillStyle = grey(238);
    ctx.fillRect(0, 0, S, S);
    for (let i = 0; i < 5000; i++) {
      ctx.fillStyle = `rgba(0,0,0,${rnd() * 0.07})`;
      ctx.fillRect(rnd() * S, rnd() * S, 3, 3);
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}

function useDisposable<T extends { dispose: () => void } | null>(value: T): T {
  useEffect(() => () => value?.dispose(), [value]);
  return value;
}

/* ------------------------------------------------------------------ */
/* Cameras                                                             */
/* ------------------------------------------------------------------ */

function FirstPersonController({
  start,
  walls,
  stairs,
  storeys,
}: {
  start: [number, number, number];
  /** Obstacles of every storey, ground floor first. */
  walls: Segment[][];
  stairs: SceneStairMesh[];
  storeys: SceneStorey[];
}) {
  const { camera, gl } = useThree();
  const keys = useRef<Record<string, boolean>>({});
  const yaw = useRef(0);
  const pitch = useRef(0);
  const dragging = useRef(false);
  const last = useRef({ x: 0, y: 0 });
  const feet = useRef(start[1] - EYE_HEIGHT);

  useEffect(() => {
    camera.position.set(start[0], start[1], start[2]);
    feet.current = start[1] - EYE_HEIGHT;
    yaw.current = 0;
    pitch.current = 0;
  }, [camera, start]);

  useEffect(() => {
    const dom = gl.domElement;
    // A finger on the picture looks around instead of scrolling the page
    const touchAction = dom.style.touchAction;
    dom.style.touchAction = "none";
    const onDown = (e: PointerEvent) => {
      dragging.current = true;
      last.current = { x: e.clientX, y: e.clientY };
    };
    const onUp = () => {
      dragging.current = false;
    };
    const onMove = (e: PointerEvent) => {
      if (!dragging.current) return;
      yaw.current -= (e.clientX - last.current.x) * 0.004;
      pitch.current = Math.max(-1.2, Math.min(1.2, pitch.current - (e.clientY - last.current.y) * 0.004));
      last.current = { x: e.clientX, y: e.clientY };
    };
    const typing = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      return !!t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA");
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (typing(e)) return;
      keys.current[e.code] = true;
      if (e.code.startsWith("Arrow")) e.preventDefault();
    };
    const onKeyUp = (e: KeyboardEvent) => {
      keys.current[e.code] = false;
    };
    const onBlur = () => {
      keys.current = {};
    };
    dom.addEventListener("pointerdown", onDown);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    window.addEventListener("blur", onBlur);
    return () => {
      dom.style.touchAction = touchAction;
      dom.removeEventListener("pointerdown", onDown);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
      window.removeEventListener("blur", onBlur);
    };
  }, [gl]);

  const forward = useMemo(() => new THREE.Vector3(), []);
  const right = useMemo(() => new THREE.Vector3(), []);
  const up = useMemo(() => new THREE.Vector3(0, 1, 0), []);
  const from = useMemo(() => new THREE.Vector3(), []);
  const euler = useMemo(() => new THREE.Euler(0, 0, 0, "YXZ"), []);

  useFrame((_, delta) => {
    euler.set(pitch.current, yaw.current, 0);
    camera.quaternion.setFromEuler(euler);
    const run = keys.current["ShiftLeft"] || keys.current["ShiftRight"];
    const speed = (run ? 3.0 : 1.4) * Math.min(delta, 0.05); // walking pace, m/s
    from.copy(camera.position);
    forward.set(0, 0, -1).applyAxisAngle(up, yaw.current);
    right.set(1, 0, 0).applyAxisAngle(up, yaw.current);
    if (keys.current["KeyW"] || keys.current["ArrowUp"]) camera.position.addScaledVector(forward, speed);
    if (keys.current["KeyS"] || keys.current["ArrowDown"]) camera.position.addScaledVector(forward, -speed);
    if (keys.current["KeyD"] || keys.current["ArrowRight"]) camera.position.addScaledVector(right, speed);
    if (keys.current["KeyA"] || keys.current["ArrowLeft"]) camera.position.addScaledVector(right, -speed);

    const pos = camera.position;
    const obstacles = walls[storeyAt(feet.current, storeys)] ?? [];
    const ground = (x: number, z: number) => groundHeight(x, z, feet.current, stairs, storeys);
    const reachable = (x: number, z: number) => Math.abs(ground(x, z) - feet.current) <= MAX_STEP;
    let [x, z] = resolveCircle(pos.x, pos.z, BODY_RADIUS, obstacles);
    // The side of a staircase or the edge of a stairwell stops you, but lets you slide along it
    if (!reachable(x, z)) {
      if (reachable(x, from.z)) z = from.z;
      else if (reachable(from.x, z)) x = from.x;
      else [x, z] = [from.x, from.z];
    }
    feet.current = ground(x, z);
    // Ease the eye height so that steps feel like a climb instead of jumps
    const eye = feet.current + EYE_HEIGHT;
    pos.set(x, pos.y + (eye - pos.y) * Math.min(1, delta * 12), z);
  });

  return null;
}

/** Hands the renderer to code outside the canvas, for images and films. */
function StudioBridge({ onStudio }: { onStudio: (studio: Studio | null) => void }) {
  const get = useThree((s) => s.get);
  useEffect(() => {
    onStudio({ get });
    return () => onStudio(null);
  }, [get, onStudio]);
  return null;
}

/** Plays a planned tour in the window. */
function TourCamera({ tour, playing, onPose, onEnd }: TourPlayback) {
  const time = useRef(0);
  useEffect(() => {
    time.current = 0;
  }, [tour, playing]);
  useFrame(({ camera }, delta) => {
    if (playing) time.current += Math.min(delta, 0.1);
    const pose = tour.pose(time.current);
    applyPose(camera, pose);
    onPose?.(pose);
    if (playing && time.current >= tour.duration) onEnd?.();
  });
  return null;
}

function CameraRig({
  link,
  linkId = "",
  preset,
  trigger,
  boundsSize,
  fitRadius,
  targetY,
  orthographic,
}: {
  link?: CameraLink;
  linkId?: string;
  preset: View3DSettings["cameraPreset"];
  trigger: number;
  boundsSize: number;
  /** Radius of a sphere around the whole building. */
  fitRadius: number;
  targetY: number;
  orthographic: boolean;
}) {
  const { camera, size } = useThree();
  const controlsRef = useRef<OrbitControlsImpl>(null);

  useEffect(() => {
    // Distance at which the whole building fits a 45 degree view, also in narrow windows
    const halfFov = Math.atan(Math.tan(Math.PI / 8) * Math.min(1, size.width / Math.max(1, size.height)));
    const dist = fitRadius / Math.sin(halfFov);
    let dir: [number, number, number] = [0.56, 0.52, 0.64];
    if (preset === "top") dir = [0, 1, 0.0001];
    else if (preset === "front") dir = [0, 0.19, 0.98];
    else if (preset === "side") dir = [0.98, 0.19, 0];
    const pos: [number, number, number] = [dir[0] * dist, targetY + dir[1] * dist, dir[2] * dist];

    camera.position.set(...pos);
    camera.lookAt(0, targetY, 0);
    if (orthographic && camera instanceof THREE.OrthographicCamera) {
      camera.zoom = Math.max(4, (Math.min(size.width, size.height) / (boundsSize * 1.25)) * 0.95);
      camera.updateProjectionMatrix();
    }
    if (controlsRef.current) {
      controlsRef.current.target.set(0, targetY, 0);
      controlsRef.current.update();
    }
    // size intentionally excluded: resizing the window should not reset the user's view
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preset, trigger, boundsSize, fitRadius, targetY, camera, orthographic]);

  // Linked views follow each other; a view being moved by its neighbour does not answer back
  const following = useRef(false);
  useEffect(
    () =>
      link?.subscribe(linkId, (v) => {
        const controls = controlsRef.current;
        if (!controls) return;
        following.current = true;
        camera.position.set(...v.position);
        controls.target.set(...v.target);
        if (camera instanceof THREE.OrthographicCamera && camera.zoom !== v.zoom) {
          camera.zoom = v.zoom;
          camera.updateProjectionMatrix();
        }
        controls.update();
        following.current = false;
      }),
    [link, linkId, camera]
  );
  const publish = () => {
    const controls = controlsRef.current;
    if (!link || !controls || following.current) return;
    link.publish(linkId, {
      position: camera.position.toArray(),
      target: controls.target.toArray() as [number, number, number],
      zoom: camera.zoom,
    });
  };

  return (
    <OrbitControls
      ref={controlsRef}
      onChange={link ? publish : undefined}
      makeDefault
      enableDamping
      dampingFactor={0.08}
      maxPolarAngle={Math.PI / 2 - 0.02}
      minDistance={1}
      maxDistance={fitRadius * 12}
    />
  );
}

/* ------------------------------------------------------------------ */
/* Meshes                                                              */
/* ------------------------------------------------------------------ */

function buildGeometry(vertices?: number[], indices?: number[]): THREE.BufferGeometry | null {
  if (!vertices?.length || !indices?.length) return null;
  const indexed = new THREE.BufferGeometry();
  indexed.setAttribute("position", new THREE.Float32BufferAttribute(vertices, 3));
  indexed.setIndex(indices);
  // Unshared vertices give crisp edges and let every face have its own texture coordinates
  const geo = indexed.toNonIndexed();
  indexed.dispose();
  geo.computeVertexNormals();
  geo.computeBoundingSphere();

  // UVs in metres: u runs horizontally along the face, v up the wall or roof slope
  const pos = geo.getAttribute("position");
  const nor = geo.getAttribute("normal");
  const uv = new Float32Array(pos.count * 2);
  for (let i = 0; i < pos.count; i++) {
    const [x, y, z] = [pos.getX(i), pos.getY(i), pos.getZ(i)];
    const [nx, ny, nz] = [nor.getX(i), nor.getY(i), nor.getZ(i)];
    const flat = Math.hypot(nx, nz);
    if (flat < 0.05) {
      uv[i * 2] = x;
      uv[i * 2 + 1] = z;
    } else {
      const tx = nz / flat;
      const tz = -nx / flat;
      uv[i * 2] = x * tx + z * tz;
      uv[i * 2 + 1] = ny * tz * x + flat * y - ny * tx * z;
    }
  }
  geo.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
  return geo;
}

function WallMesh({
  wall,
  material,
}: {
  wall: SceneWallMesh;
  material: THREE.Material;
}) {
  const geometry = useDisposable(useMemo(() => buildGeometry(wall.vertices, wall.indices), [wall.vertices, wall.indices]));
  if (geometry) return <mesh geometry={geometry} material={material} castShadow receiveShadow />;
  if (!wall.position || !wall.size) return null;
  return (
    <mesh position={wall.position} rotation={[0, wall.rotation_y || 0, 0]} material={material} castShadow receiveShadow>
      <boxGeometry args={wall.size} />
    </mesh>
  );
}

/** Footprint-shaped solid (slab / roof) with a box fallback for older models. */
function SolidMesh({ solid, material, boxBottomAligned = false }: { solid: SceneSolid; material: THREE.Material; boxBottomAligned?: boolean }) {
  const geometry = useDisposable(useMemo(() => buildGeometry(solid.vertices, solid.indices), [solid.vertices, solid.indices]));
  if (geometry) return <mesh geometry={geometry} material={material} castShadow receiveShadow />;
  const pos: [number, number, number] = boxBottomAligned
    ? [solid.position[0], solid.position[1] + solid.size[1] / 2, solid.position[2]]
    : solid.position;
  return (
    <mesh position={pos} material={material} castShadow receiveShadow>
      <boxGeometry args={solid.size} />
    </mesh>
  );
}

function FlatPolygonMesh({
  mesh,
  material,
  onSelect,
  receiveShadow = true,
  castShadow = false,
}: {
  mesh: SceneFloorMesh;
  material: THREE.Material;
  onSelect?: () => void;
  receiveShadow?: boolean;
  castShadow?: boolean;
}) {
  const geometry = useDisposable(
    useMemo(() => {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.Float32BufferAttribute(mesh.vertices_2d.flatMap(([x, z]) => [x, mesh.y, z]), 3));
      geo.setAttribute("uv", new THREE.Float32BufferAttribute(mesh.vertices_2d.flatMap(([x, z]) => [x * 0.25, z * 0.25]), 2));
      geo.setIndex(mesh.indices);
      geo.computeVertexNormals();
      return geo;
    }, [mesh])
  );
  return (
    <mesh
      geometry={geometry}
      material={material}
      receiveShadow={receiveShadow}
      castShadow={castShadow}
      onClick={
        onSelect
          ? (e) => {
              e.stopPropagation();
              onSelect();
            }
          : undefined
      }
    />
  );
}

/** Mesh given only by vertices and indices (storey slabs, gable walls). */
function RawMesh({
  data,
  material,
  castShadow = true,
}: {
  data: { vertices: number[]; indices: number[] };
  material: THREE.Material;
  castShadow?: boolean;
}) {
  const geometry = useDisposable(useMemo(() => buildGeometry(data.vertices, data.indices), [data.vertices, data.indices]));
  return geometry && <mesh geometry={geometry} material={material} castShadow={castShadow} receiveShadow />;
}

type Mats = {
  frame: THREE.Material;
  glass: THREE.Material;
  door: THREE.Material;
  metal: THREE.Material;
};

/** Sectional garage door: horizontal panels that slide up under the ceiling. */
function GarageDoor({ d, mats, open }: { d: SceneOpeningMesh; mats: Mats; open: boolean }) {
  const [w, h, depth] = d.size;
  const panels = Math.max(3, Math.round(h / 0.5));
  const panelH = h / panels;
  return (
    <group position={d.position} rotation={[0, d.rotation_y, 0]}>
      {[-1, 1].map((side) => (
        <mesh key={side} position={[side * (w / 2 - 0.03), 0, 0]} material={mats.door} castShadow>
          <boxGeometry args={[0.06, h, depth]} />
        </mesh>
      ))}
      {!open &&
        Array.from({ length: panels }, (_, i) => (
          <mesh key={i} position={[0, -h / 2 + (i + 0.5) * panelH, 0]} material={mats.door} castShadow receiveShadow>
            <boxGeometry args={[w - 0.12, panelH - 0.015, 0.05]} />
          </mesh>
        ))}
    </group>
  );
}

function DoorModel({ d, style, mats, open }: { d: SceneOpeningMesh; style: ModelCustomization["door_style"]; mats: Mats; open: boolean }) {
  const [w, h, depth] = d.size;
  const jamb = 0.05;
  const leafT = 0.04;
  const clearW = Math.max(0.2, w - 2 * jamb);
  const leafH = Math.max(0.2, h - jamb - 0.01);
  const leafY = -h / 2 + leafH / 2 + 0.005;
  const double = style === "double" || d.swing_direction === "double";
  const sliding = d.swing_direction === "sliding";
  const leaves = double ? [-clearW / 4, clearW / 4] : [0];
  // Hinge at the start of the wall unless the plan says right; "out" opens towards local +z
  const right = !!d.swing_direction?.startsWith("right");
  const out = d.swing_direction?.endsWith("in") ? -1 : 1;
  const leafW = double ? clearW / 2 - 0.004 : clearW - 0.006;

  if (d.style === "opening") return null;
  if (d.style === "garage") return <GarageDoor d={d} mats={mats} open={open} />;

  return (
    <group position={d.position} rotation={[0, d.rotation_y, 0]}>
      {/* Frame: two jambs and a head */}
      <mesh position={[-w / 2 + jamb / 2, 0, 0]} material={mats.frame} castShadow>
        <boxGeometry args={[jamb, h, depth]} />
      </mesh>
      <mesh position={[w / 2 - jamb / 2, 0, 0]} material={mats.frame} castShadow>
        <boxGeometry args={[jamb, h, depth]} />
      </mesh>
      <mesh position={[0, h / 2 - jamb / 2, 0]} material={mats.frame} castShadow>
        <boxGeometry args={[w, jamb, depth]} />
      </mesh>

      {leaves.map((x, i) => {
        const handleX = (double ? i === 0 : !right) ? leafW / 2 - 0.08 : -leafW / 2 + 0.08;
        const z = sliding ? depth / 2 - leafT / 2 - 0.01 : 0;
        // Handles are on the free edge, so the hinge is on the other side
        const hinge = x - Math.sign(handleX) * (leafW / 2);
        const position: [number, number, number] = !open
          ? [x, leafY, z]
          : sliding
          ? [x - clearW * 0.95, leafY, z]
          : [hinge, leafY, (out * leafW) / 2];
        return (
          <group key={i} position={position} rotation={[0, open && !sliding ? (-out * Math.sign(handleX) * Math.PI) / 2 : 0, 0]}>
            {style === "glass" ? (
              <>
                {/* Glazed leaf: stiles and rails around a glass panel */}
                {[
                  [-leafW / 2 + 0.04, 0, 0.08, leafH],
                  [leafW / 2 - 0.04, 0, 0.08, leafH],
                  [0, leafH / 2 - 0.05, leafW, 0.1],
                  [0, -leafH / 2 + 0.08, leafW, 0.16],
                ].map(([px, py, sw, sh], k) => (
                  <mesh key={k} position={[px, py, 0]} material={mats.door} castShadow>
                    <boxGeometry args={[sw, sh, leafT]} />
                  </mesh>
                ))}
                <mesh position={[0, 0.03, 0]} material={mats.glass}>
                  <boxGeometry args={[leafW - 0.16, leafH - 0.26, 0.012]} />
                </mesh>
              </>
            ) : (
              <mesh material={mats.door} castShadow receiveShadow>
                <boxGeometry args={[leafW, leafH, leafT]} />
              </mesh>
            )}
            {style === "paneled" &&
              [-1, 1].flatMap((side) =>
                [0.22, -0.2].map((fy, k) => (
                  <mesh key={`${side}-${k}`} position={[0, fy * leafH, side * (leafT / 2 + 0.006)]} material={mats.door} castShadow>
                    <boxGeometry args={[leafW * 0.62, leafH * 0.32, 0.012]} />
                  </mesh>
                ))
              )}
            {/* Handles on both faces */}
            {[-1, 1].map((side) =>
              style === "modern_flush" ? (
                <mesh key={side} position={[handleX, 0.05 - leafY - h / 2 + 1.05 - 0.05, side * (leafT / 2 + 0.02)]} material={mats.metal}>
                  <boxGeometry args={[0.02, 0.35, 0.02]} />
                </mesh>
              ) : (
                <mesh key={side} position={[handleX, -leafY - h / 2 + 1.0, side * (leafT / 2 + 0.025)]} material={mats.metal}>
                  <boxGeometry args={[0.12, 0.02, 0.025]} />
                </mesh>
              )
            )}
          </group>
        );
      })}
    </group>
  );
}

function WindowModel({ win, style, mats }: { win: SceneOpeningMesh; style: ModelCustomization["window_style"]; mats: Mats }) {
  const [w, h] = win.size;
  const f = style === "picture" ? 0.04 : 0.06; // frame profile
  const fd = 0.08; // frame depth
  const innerW = Math.max(0.1, w - 2 * f);
  const innerH = Math.max(0.1, h - 2 * f);

  const mullions: number[] =
    style === "casement" ? [0] : style === "bay" ? [-innerW / 6, innerW / 6] : [];

  return (
    <group position={win.position} rotation={[0, win.rotation_y, 0]}>
      {/* Outer frame */}
      <mesh position={[0, h / 2 - f / 2, 0]} material={mats.frame} castShadow>
        <boxGeometry args={[w, f, fd]} />
      </mesh>
      <mesh position={[0, -h / 2 + f / 2, 0]} material={mats.frame} castShadow>
        <boxGeometry args={[w, f, fd + 0.04]} />
      </mesh>
      <mesh position={[-w / 2 + f / 2, 0, 0]} material={mats.frame} castShadow>
        <boxGeometry args={[f, h, fd]} />
      </mesh>
      <mesh position={[w / 2 - f / 2, 0, 0]} material={mats.frame} castShadow>
        <boxGeometry args={[f, h, fd]} />
      </mesh>

      {style === "sliding" ? (
        // Two overlapping sashes in separate tracks
        [-1, 1].map((side) => {
          const sashW = innerW / 2 + 0.03;
          return (
            <group key={side} position={[(side * innerW) / 4 + (side === -1 ? 0.015 : -0.015), 0, side * 0.018]}>
              <mesh material={mats.glass}>
                <boxGeometry args={[sashW - 0.06, innerH - 0.06, 0.008]} />
              </mesh>
              {[
                [-sashW / 2 + 0.015, 0, 0.03, innerH],
                [sashW / 2 - 0.015, 0, 0.03, innerH],
                [0, innerH / 2 - 0.015, sashW, 0.03],
                [0, -innerH / 2 + 0.015, sashW, 0.03],
              ].map(([px, py, sw, sh], k) => (
                <mesh key={k} position={[px, py, 0]} material={mats.frame}>
                  <boxGeometry args={[sw, sh, 0.03]} />
                </mesh>
              ))}
            </group>
          );
        })
      ) : (
        <>
          <mesh material={mats.glass}>
            <boxGeometry args={[innerW, innerH, 0.01]} />
          </mesh>
          {mullions.map((x) => (
            <mesh key={x} position={[x, 0, 0]} material={mats.frame} castShadow>
              <boxGeometry args={[0.045, innerH, fd * 0.8]} />
            </mesh>
          ))}
        </>
      )}
    </group>
  );
}

/* ------------------------------------------------------------------ */
/* Scene                                                               */
/* ------------------------------------------------------------------ */

const LIGHTING = {
  daylight: { ambient: 0.45, sunColor: "#fff8eb", sunIntensity: 2.2, env: 0.55, bg: "#0b111b" },
  warm_evening: { ambient: 0.3, sunColor: "#ffc58a", sunIntensity: 1.5, env: 0.35, bg: "#0c0f17" },
  studio: { ambient: 0.75, sunColor: "#ffffff", sunIntensity: 1.2, env: 0.7, bg: "#111620" },
} as const;

const WALL_FINISH: Record<ModelCustomization["wall_material"], { roughness: number; metalness: number }> = {
  plaster: { roughness: 0.85, metalness: 0 },
  brick: { roughness: 0.95, metalness: 0 },
  concrete: { roughness: 0.9, metalness: 0.02 },
  wood_panel: { roughness: 0.6, metalness: 0 },
};

const FLOOR_FINISH: Record<ModelCustomization["floor_material"], { roughness: number; metalness: number }> = {
  hardwood: { roughness: 0.5, metalness: 0 },
  tile: { roughness: 0.3, metalness: 0 },
  marble: { roughness: 0.15, metalness: 0.02 },
  carpet: { roughness: 0.98, metalness: 0 },
  concrete: { roughness: 0.85, metalness: 0 },
};

function polyCentroid(pts: [number, number][]): [number, number] {
  let a = 0, cx = 0, cz = 0;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const f = pts[j][0] * pts[i][1] - pts[i][0] * pts[j][1];
    a += f;
    cx += (pts[j][0] + pts[i][0]) * f;
    cz += (pts[j][1] + pts[i][1]) * f;
  }
  if (Math.abs(a) < 1e-9) return [0, 0];
  return [cx / (3 * a), cz / (3 * a)];
}

export default function HouseScene({
  scene,
  customization,
  view3d,
  units,
  onSelectRoom,
  onSelectFurniture,
  onMoveFurniture,
  onStudio,
  playback = null,
  cameraLink,
  linkId,
}: {
  scene: Scene3DData;
  customization: ModelCustomization;
  view3d: View3DSettings;
  onSelectRoom?: (roomId: string | null) => void;
  /** Without these two, furniture is only looked at. */
  onSelectFurniture?: (furnId: string | null) => void;
  onMoveFurniture?: (furnId: string, x: number, z: number) => void;
  units: Units;
  onStudio?: (studio: Studio | null) => void;
  playback?: TourPlayback | null;
  cameraLink?: CameraLink;
  linkId?: string;
}) {
  const isStructural = view3d.mode === "structural";
  const backdrop = view3d.backdrop;
  const storeys = useMemo(() => storeysOf(scene), [scene]);
  const boundsSize = Math.max(scene.slab.size[0], scene.slab.size[2], 6);
  const totalH = storeys[storeys.length - 1].base + storeys[storeys.length - 1].wall_height;
  const topY = Math.max(totalH, scene.roof.peak_y ?? 0);
  const fitRadius = Math.max(5, 0.5 * Math.hypot(scene.slab.size[0], scene.slab.size[2], topY));
  const light = LIGHTING[customization.lighting_preset] ?? LIGHTING.daylight;

  // Stairs can take a walkthrough to any storey, so all of them stay visible
  const filterFloor = (floorIdx: number) => view3d.firstPerson || view3d.visibleFloor === "all" || view3d.visibleFloor === floorIdx;
  const topVisibleFloor = view3d.visibleFloor === "all" ? scene.num_floors - 1 : Math.min(view3d.visibleFloor, scene.num_floors - 1);

  const cutaway = view3d.cutaway && !view3d.firstPerson;
  // Dollhouse cut: keep everything below 1.2 m above the top visible floor
  const cutPlane = useMemo(
    () => (cutaway ? new THREE.Plane(new THREE.Vector3(0, -1, 0), storeys[topVisibleFloor].base + 1.2) : null),
    [cutaway, topVisibleFloor, storeys]
  );
  const clip = useMemo(() => (cutPlane ? [cutPlane] : []), [cutPlane]);

  const floorTexture = useDisposable(
    useMemo(
      () => (isStructural ? null : makeFloorTexture(customization.floor_material, customization.floor_color)),
      [isStructural, customization.floor_material, customization.floor_color]
    )
  );

  const finish = WALL_FINISH[customization.wall_material] ?? WALL_FINISH.plaster;
  const floorFinish = FLOOR_FINISH[customization.floor_material] ?? FLOOR_FINISH.hardwood;

  const wallTexture = useDisposable(
    useMemo(
      () => (isStructural || customization.wall_material === "plaster" ? null : makeSurfaceTexture(customization.wall_material)),
      [isStructural, customization.wall_material]
    )
  );
  const pitchedRoof = (scene.roof.type ?? "flat") !== "flat";
  const roofTexture = useDisposable(
    useMemo(() => (isStructural || !pitchedRoof ? null : makeSurfaceTexture("roof")), [isStructural, pitchedRoof])
  );

  const extWallMat = useDisposable(
    useMemo(
      () =>
        new THREE.MeshStandardMaterial({
          color: isStructural ? "#e2e8f0" : customization.exterior_wall_color,
          map: wallTexture,
          roughness: isStructural ? 0.9 : finish.roughness,
          metalness: isStructural ? 0 : finish.metalness,
          side: THREE.DoubleSide,
          clippingPlanes: clip,
          clipShadows: true,
        }),
      [isStructural, customization.exterior_wall_color, wallTexture, finish, clip]
    )
  );
  const intWallMat = useDisposable(
    useMemo(
      () =>
        new THREE.MeshStandardMaterial({
          color: isStructural ? "#cbd5e1" : customization.wall_color,
          map: wallTexture,
          roughness: isStructural ? 0.9 : finish.roughness,
          metalness: isStructural ? 0 : finish.metalness,
          side: THREE.DoubleSide,
          clippingPlanes: clip,
          clipShadows: true,
        }),
      [isStructural, customization.wall_color, wallTexture, finish, clip]
    )
  );
  const floorMat = useDisposable(
    useMemo(
      () =>
        new THREE.MeshStandardMaterial({
          color: isStructural ? "#94a3b8" : "#ffffff",
          map: floorTexture,
          roughness: isStructural ? 0.95 : floorFinish.roughness,
          metalness: isStructural ? 0 : floorFinish.metalness,
          side: THREE.DoubleSide,
          polygonOffset: true,
          polygonOffsetFactor: -1,
        }),
      [isStructural, floorTexture, floorFinish]
    )
  );
  const floorSelectedMat = useDisposable(
    useMemo(() => new THREE.MeshStandardMaterial({ color: "#38bdf8", roughness: 0.6, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -1 }), [])
  );
  const floorDimmedMat = useDisposable(
    useMemo(
      () => new THREE.MeshStandardMaterial({ color: "#64748b", transparent: true, opacity: 0.2, side: THREE.DoubleSide, depthWrite: false }),
      []
    )
  );
  const stairMat = useDisposable(
    useMemo(() => new THREE.MeshStandardMaterial({ color: "#a8b0bc", roughness: 0.6, clippingPlanes: clip }), [clip])
  );
  const ceilingMat = useDisposable(
    useMemo(
      () =>
        new THREE.MeshStandardMaterial({
          color: isStructural ? "#e2e8f0" : customization.ceiling_color,
          roughness: 0.95,
          side: THREE.DoubleSide,
          clippingPlanes: clip,
        }),
      [isStructural, customization.ceiling_color, clip]
    )
  );
  // Rooms with finishes of their own
  const roomMats = useMemo(() => {
    const out = new Map<string, { floor?: THREE.Material; wall?: THREE.Material; ceiling?: THREE.Material }>();
    if (isStructural) return out;
    for (const [roomId, f] of Object.entries(customization.room_finishes ?? {})) {
      const kind = f.floor_material ?? customization.floor_material;
      out.set(roomId, {
        floor:
          f.floor_material || f.floor_color
            ? new THREE.MeshStandardMaterial({
                map: makeFloorTexture(kind, f.floor_color ?? customization.floor_color),
                ...FLOOR_FINISH[kind],
                side: THREE.DoubleSide,
                polygonOffset: true,
                polygonOffsetFactor: -1,
              })
            : undefined,
        wall: f.wall_color
          ? new THREE.MeshStandardMaterial({ color: f.wall_color, map: wallTexture, ...finish, side: THREE.DoubleSide, clippingPlanes: clip })
          : undefined,
        ceiling: f.ceiling_color
          ? new THREE.MeshStandardMaterial({ color: f.ceiling_color, roughness: 0.95, side: THREE.DoubleSide, clippingPlanes: clip })
          : undefined,
      });
    }
    return out;
  }, [isStructural, customization.room_finishes, customization.floor_material, customization.floor_color, wallTexture, finish, clip]);
  useEffect(
    () => () => {
      for (const m of roomMats.values()) {
        (m.floor as THREE.MeshStandardMaterial | undefined)?.map?.dispose();
        for (const mat of [m.floor, m.wall, m.ceiling]) mat?.dispose();
      }
    },
    [roomMats]
  );
  const slabMat = useDisposable(useMemo(() => new THREE.MeshStandardMaterial({ color: "#475569", roughness: 0.95 }), []));
  const roofMat = useDisposable(
    useMemo(
      () =>
        new THREE.MeshStandardMaterial({
          color: isStructural ? "#94a3b8" : customization.roof_color,
          map: roofTexture,
          roughness: 0.85,
        }),
      [isStructural, customization.roof_color, roofTexture]
    )
  );
  const mats: Mats = {
    frame: useDisposable(
      useMemo(
        () =>
          new THREE.MeshStandardMaterial({
            color: isStructural ? "#64748b" : customization.window_frame_color,
            roughness: 0.45,
            clippingPlanes: clip,
          }),
        [isStructural, customization.window_frame_color, clip]
      )
    ),
    glass: useDisposable(
      useMemo(
        () =>
          new THREE.MeshStandardMaterial({
            color: "#a5d8f3",
            transparent: true,
            opacity: 0.32,
            roughness: 0.05,
            metalness: 0.1,
            depthWrite: false,
            side: THREE.DoubleSide,
            clippingPlanes: clip,
          }),
        [clip]
      )
    ),
    door: useDisposable(
      useMemo(
        () =>
          new THREE.MeshStandardMaterial({
            color: isStructural ? "#10b981" : customization.door_color,
            roughness: 0.55,
            clippingPlanes: clip,
          }),
        [isStructural, customization.door_color, clip]
      )
    ),
    metal: useDisposable(
      useMemo(() => new THREE.MeshStandardMaterial({ color: "#c0c6cf", metalness: 0.85, roughness: 0.25, clippingPlanes: clip }), [clip])
    ),
  };
  // Door frames use the door colour, window frames the window frame colour
  const doorMats: Mats = useMemo(() => ({ ...mats, frame: mats.door }), [mats.door, mats.glass, mats.metal]); // eslint-disable-line react-hooks/exhaustive-deps

  // Walkthrough: start in the selected room, else the largest room of the chosen storey
  const walkFloor = view3d.visibleFloor === "all" ? 0 : topVisibleFloor;
  const walls2d = useMemo(
    () => (view3d.firstPerson ? Array.from({ length: scene.num_floors }, (_, f) => obstacles(scene, f)) : []),
    [scene, view3d.firstPerson]
  );
  const walkStart = useMemo<[number, number, number]>(() => {
    const candidates = scene.floors.filter((f) => f.floor === walkFloor);
    let best = candidates.find((f) => f.room_id === view3d.selectedRoomId) ?? null;
    if (!best) for (const f of candidates) if (!best || (f.area_sqm ?? 0) > (best.area_sqm ?? 0)) best = f;
    if (!best) return [0, storeys[walkFloor].base + EYE_HEIGHT, 0];
    const [cx, cz] = polyCentroid(best.vertices_2d);
    return [cx, best.y + EYE_HEIGHT, cz];
    // Selecting another room must not move someone who is already walking
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scene.floors, walkFloor, storeys, view3d.firstPerson]);

  const roomFloor = useMemo(() => {
    const m = new Map<string, number>();
    for (const f of scene.floors) m.set(f.room_id, Math.min(f.floor, m.get(f.room_id) ?? f.floor));
    return m;
  }, [scene.floors]);

  // Sun study replaces the preset's light with the real sun direction
  const sun = useMemo(() => (view3d.sun.enabled ? sunPosition(view3d.sun) : null), [view3d.sun]);
  const sunUp = sun ? Math.max(0, Math.min(1, sun.elevationDeg / 8)) : 1;
  const sunDistance = boundsSize * 1.6 + totalH * 2;
  const sunPos: [number, number, number] = sun
    ? [sun.direction[0] * sunDistance, sun.direction[1] * sunDistance, sun.direction[2] * sunDistance]
    : [-boundsSize * 0.6, boundsSize * 0.8 + totalH * 2, boundsSize * 0.8];
  const sunColor = sun && sun.elevationDeg < 15 ? "#ffb070" : light.sunColor;

  const showCeilings = (view3d.showCeilings || view3d.firstPerson) && !cutaway;
  const shadowExtent = boundsSize * 0.8 + 2;
  const orthographic = view3d.cameraMode === "orthographic" && !view3d.firstPerson;

  return (
    <Canvas
      shadows
      dpr={[1, 2]}
      gl={{ preserveDrawingBuffer: true, antialias: true, localClippingEnabled: true }}
      onPointerMissed={() => {
        if (view3d.firstPerson) return;
        onSelectRoom?.(null);
        onSelectFurniture?.(null);
      }}
      className="w-full h-full"
    >
      {backdrop === "dark" ? (
        <color attach="background" args={[light.bg]} />
      ) : (
        <Surroundings
          key={backdrop}
          backdrop={backdrop}
          sun={sunPos}
          evening={!sun && customization.lighting_preset === "warm_evening"}
          groundY={-scene.floor_thickness - 0.005}
        />
      )}
      {onStudio && <StudioBridge onStudio={onStudio} />}

      {orthographic ? (
        <OrthographicCamera makeDefault near={-500} far={1000} />
      ) : (
        <PerspectiveCamera makeDefault fov={view3d.firstPerson ? 70 : 45} near={0.05} far={Math.max(300, boundsSize * 20)} />
      )}

      {playback ? (
        <TourCamera {...playback} />
      ) : view3d.firstPerson ? (
        <FirstPersonController start={walkStart} walls={walls2d} stairs={scene.staircases} storeys={storeys} />
      ) : (
        <CameraRig
          link={cameraLink}
          linkId={linkId}
          preset={view3d.cameraPreset}
          trigger={view3d.cameraTrigger}
          boundsSize={boundsSize}
          fitRadius={fitRadius}
          targetY={topY / 2}
          orthographic={orthographic}
        />
      )}

      <ambientLight intensity={light.ambient * (0.35 + 0.65 * sunUp)} />
      {/* Indoors, light thrown back by the floor brightens walls and ceilings */}
      <hemisphereLight
        key={view3d.firstPerson ? "indoors" : "outdoors"}
        args={view3d.firstPerson ? ["#e8eef7", "#d9c8b2", 1.5] : ["#dbeafe", "#3f3a33", 0.35]}
      />
      <directionalLight
        position={sunPos}
        intensity={light.sunIntensity * sunUp}
        color={sunColor}
        castShadow
        shadow-mapSize-width={2048}
        shadow-mapSize-height={2048}
        shadow-bias={-0.0004}
        shadow-normalBias={0.02}
        shadow-camera-left={-shadowExtent}
        shadow-camera-right={shadowExtent}
        shadow-camera-top={shadowExtent}
        shadow-camera-bottom={-shadowExtent}
        shadow-camera-near={0.5}
        shadow-camera-far={boundsSize * 5 + totalH * 4}
      />
      {!isStructural && (
        // Locally generated environment map: no network fetch, works offline
        <Environment resolution={128} frames={1} environmentIntensity={light.env * (0.35 + 0.65 * sunUp)}>
          <Lightformer intensity={2} position={[0, 10, 0]} rotation-x={Math.PI / 2} scale={[20, 20, 1]} />
          <Lightformer intensity={1} position={[10, 4, 6]} rotation-y={-Math.PI / 2} scale={[12, 6, 1]} color={light.sunColor} />
          <Lightformer intensity={0.6} position={[-10, 3, -6]} rotation-y={Math.PI / 2} scale={[12, 6, 1]} color="#cbd5e1" />
        </Environment>
      )}

      {backdrop === "dark" && <Grid
        args={[Math.ceil(boundsSize * 3), Math.ceil(boundsSize * 3)]}
        position={[0, -scene.floor_thickness - 0.005, 0]}
        cellSize={1}
        sectionSize={5}
        cellColor="#1e293b"
        sectionColor="#334155"
        fadeDistance={boundsSize * 3}
        infiniteGrid
      />}

      <SolidMesh solid={scene.slab} material={slabMat} />
      {scene.storey_slabs
        ?.filter((sl) => filterFloor(sl.floor))
        .map((sl) => <RawMesh key={sl.id} data={sl} material={slabMat} />)}

      {view3d.showWalls &&
        scene.walls
          .filter((w) => filterFloor(w.floor))
          .map((w) => <WallMesh key={w.id} wall={w} material={w.is_exterior ? extWallMat : intWallMat} />)}

      {view3d.showWalls &&
        scene.wall_faces
          ?.filter((w) => filterFloor(w.floor) && roomMats.get(w.room_id)?.wall)
          .map((w) => <RawMesh key={w.id} data={w} material={roomMats.get(w.room_id)!.wall!} castShadow={false} />)}

      {view3d.showWalls &&
        scene.railings?.filter((r) => filterFloor(r.floor)).map((r) => <RawMesh key={r.id} data={r} material={mats.frame} />)}
      {view3d.showWalls &&
        scene.columns?.filter((c) => filterFloor(c.floor)).map((c) => <RawMesh key={c.id} data={c} material={extWallMat} />)}

      {view3d.showWalls &&
        scene.doors
          .filter((d) => filterFloor(d.floor))
          .map((d) => <DoorModel key={d.id} d={d} style={customization.door_style} mats={doorMats} open={view3d.firstPerson} />)}

      {view3d.showWalls &&
        scene.windows
          .filter((w) => filterFloor(w.floor))
          .map((w) => <WindowModel key={w.id} win={w} style={customization.window_style} mats={mats} />)}

      {scene.floors
        .filter((f) => filterFloor(f.floor))
        .map((fl) => {
          const dimmed = view3d.isolatedRoomId !== null && view3d.isolatedRoomId !== fl.room_id;
          const selected = view3d.selectedRoomId === fl.room_id;
          return (
            <FlatPolygonMesh
              key={fl.id}
              mesh={fl}
              material={dimmed ? floorDimmedMat : selected ? floorSelectedMat : roomMats.get(fl.room_id)?.floor ?? floorMat}
              onSelect={view3d.firstPerson || !onSelectRoom ? undefined : () => onSelectRoom(fl.room_id)}
            />
          );
        })}

      {showCeilings &&
        scene.ceilings
          .filter((c) => filterFloor(c.floor))
          .map((c) => <FlatPolygonMesh key={c.id} mesh={c} material={roomMats.get(c.room_id)?.ceiling ?? ceilingMat} receiveShadow={false} castShadow />)}

      {scene.staircases
        .filter((st) => filterFloor(st.floor))
        .map((st) => {
          if (st.vertices && st.indices) {
            return <RawMesh key={st.id} data={{ vertices: st.vertices, indices: st.indices }} material={stairMat} />;
          }
          const [minX, minZ, maxX, maxZ] = st.bounds;
          const sw = Math.max(0.6, maxX - minX);
          const sd = Math.max(1.2, maxZ - minZ);
          const steps = Math.max(2, st.steps);
          const stepH = st.height / steps;
          const stepD = sd / steps;
          return (
            <group key={st.id}>
              {Array.from({ length: steps }).map((_, idx) => (
                <mesh
                  key={idx}
                  position={[0.5 * (minX + maxX), st.y_base + (idx + 0.5) * stepH, minZ + (idx + 0.5) * stepD]}
                  castShadow
                  receiveShadow
                >
                  <boxGeometry args={[sw, stepH, stepD]} />
                  <meshStandardMaterial color="#94a3b8" roughness={0.6} clippingPlanes={clip} />
                </mesh>
              ))}
            </group>
          );
        })}

      {scene.lower_roofs
        ?.filter((r) => r.terrace && filterFloor(r.floor + 1))
        .map((r) => <RawMesh key={r.id} data={r} material={stairMat} />)}

      {view3d.showRoof && !cutaway && (view3d.firstPerson || view3d.visibleFloor === "all") && (
        <>
          <SolidMesh solid={scene.roof} material={roofMat} boxBottomAligned />
          {scene.roof.gables && <RawMesh data={scene.roof.gables} material={extWallMat} />}
          {scene.lower_roofs
            ?.filter((r) => !r.terrace)
            .map((r) => (
              <group key={r.id}>
                <RawMesh data={r} material={roofMat} />
                {r.gables && <RawMesh data={r.gables} material={extWallMat} />}
              </group>
            ))}
        </>
      )}

      {!isStructural &&
        customization.furniture
          .filter((item) => view3d.isolatedRoomId === null || item.room_id === view3d.isolatedRoomId)
          .filter((item) => filterFloor(roomFloor.get(item.room_id) ?? 0))
          .map((item) => (
            <FurnitureMesh
              key={item.id}
              item={item}
              baseY={storeys[roomFloor.get(item.room_id) ?? 0]?.base ?? 0}
              selected={view3d.selectedFurnitureId === item.id && !view3d.firstPerson}
              onSelect={view3d.firstPerson || !onSelectFurniture ? undefined : () => onSelectFurniture(item.id)}
              onMove={view3d.firstPerson || !onMoveFurniture ? undefined : (x, z) => onMoveFurniture(item.id, x, z)}
            />
          ))}

      {view3d.showLabels &&
        !view3d.firstPerson &&
        scene.floors
          .filter((f) => f.floor === topVisibleFloor)
          .filter((f) => view3d.isolatedRoomId === null || view3d.isolatedRoomId === f.room_id)
          .map((f) => {
            const [x, z] = polyCentroid(f.vertices_2d);
            return (
              <RoomLabel
                key={f.id}
                position={[x, f.y + (view3d.cutaway ? 1.3 : storeys[f.floor].wall_height + 0.4), z]}
                name={f.name ?? "Room"}
                area={formatArea(f.area_sqm ?? 0, units)}
                height={Math.max(0.5, fitRadius * 0.09)}
              />
            );
          })}
    </Canvas>
  );
}
