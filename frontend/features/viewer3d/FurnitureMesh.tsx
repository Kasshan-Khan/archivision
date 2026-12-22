"use client";

import React, { Component, Suspense, useEffect, useMemo, useRef } from "react";
import type { ReactNode } from "react";
import { useThree, type ThreeEvent } from "@react-three/fiber";
import { useGLTF } from "@react-three/drei";
import * as THREE from "three";
import { api } from "@/lib/api";
import type { FurnitureItem } from "@/types/architecture";

/** Keeps one failed asset download from taking down the whole 3D canvas. */
class AssetBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(err: unknown) {
    console.warn("Furniture asset failed to load", err);
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

function SelectionRing({ item }: { item: FurnitureItem }) {
  const r = Math.max(item.dimensions[0], item.dimensions[2]);
  return (
    <mesh position={[0, 0.03, 0]} rotation={[-Math.PI / 2, 0, 0]}>
      <ringGeometry args={[r * 0.55, r * 0.62, 40]} />
      <meshBasicMaterial color="#22d3ee" side={THREE.DoubleSide} />
    </mesh>
  );
}

function GLBFurniture({ kind }: { kind: string }) {
  const gltf = useGLTF(api.furnitureGlbUrl(kind));
  const cloned = useMemo(() => {
    const c = gltf.scene.clone(true);
    c.traverse((obj) => {
      const mesh = obj as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.castShadow = true;
        mesh.receiveShadow = true;
      }
    });
    return c;
  }, [gltf.scene]);
  return <primitive object={cloned} />;
}

/** Plain box with the item's real footprint, shown while loading or if the asset is unavailable. */
function PlaceholderBox({ item }: { item: FurnitureItem }) {
  const [w, h, d] = item.dimensions;
  return (
    <mesh position={[0, h / 2, 0]} castShadow>
      <boxGeometry args={[w, h, d]} />
      <meshStandardMaterial color="#94a3b8" transparent opacity={0.55} />
    </mesh>
  );
}

export default function FurnitureMesh({
  item,
  baseY = 0,
  selected = false,
  onSelect,
  onMove,
}: {
  item: FurnitureItem;
  /** Height of the storey the item stands on. */
  baseY?: number;
  selected?: boolean;
  onSelect?: () => void;
  /** Called once when a drag ends. Dragging is off when omitted. */
  onMove?: (x: number, z: number) => void;
}) {
  const group = useRef<THREE.Group>(null);
  const { camera, gl, controls } = useThree();
  const stopDrag = useRef<(() => void) | null>(null);
  useEffect(() => () => stopDrag.current?.(), []);

  const startDrag = (e: ThreeEvent<PointerEvent>) => {
    if (!onMove || e.button !== 0) return;
    e.stopPropagation();
    onSelect?.();
    const orbit = controls as unknown as { enabled: boolean } | null;
    if (orbit) orbit.enabled = false;

    // Slide on the horizontal plane through the grabbed point, so the item stays under the cursor
    const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -e.point.y);
    const grab = e.point.clone();
    const from = { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY };
    const ray = new THREE.Raycaster();
    const hit = new THREE.Vector3();
    let target: [number, number] | null = null;

    const move = (ev: PointerEvent) => {
      if (!target && Math.hypot(ev.clientX - from.x, ev.clientY - from.y) < 4) return;
      const r = gl.domElement.getBoundingClientRect();
      ray.setFromCamera(
        new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, 1 - ((ev.clientY - r.top) / r.height) * 2),
        camera
      );
      if (!ray.ray.intersectPlane(plane, hit)) return;
      const snap = (v: number) => (ev.shiftKey ? Math.round(v * 100) / 100 : Math.round(v * 20) / 20);
      target = [snap(item.position[0] + hit.x - grab.x), snap(item.position[2] + hit.z - grab.z)];
      group.current?.position.set(target[0], item.position[1] + baseY, target[1]);
    };
    const finish = () => {
      stopDrag.current?.();
      if (target) onMove(...target);
    };
    stopDrag.current = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
      if (orbit) orbit.enabled = true;
      stopDrag.current = null;
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", finish);
    window.addEventListener("pointercancel", finish);
  };

  const placeholder = <PlaceholderBox item={item} />;
  return (
    <group
      ref={group}
      position={[item.position[0], item.position[1] + baseY, item.position[2]]}
      rotation={[0, item.rotation_y, 0]}
      onPointerDown={onMove ? startDrag : undefined}
      onClick={onSelect ? (e) => e.stopPropagation() : undefined}
    >
      <AssetBoundary fallback={placeholder}>
        <Suspense fallback={placeholder}>
          <GLBFurniture kind={item.kind} />
        </Suspense>
      </AssetBoundary>
      {selected && <SelectionRing item={item} />}
    </group>
  );
}
