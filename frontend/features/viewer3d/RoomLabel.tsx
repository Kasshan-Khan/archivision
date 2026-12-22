"use client";

import React, { useEffect, useMemo } from "react";
import * as THREE from "three";

/** Drawn on a canvas, so it needs no font download and appears in screenshots. */
export default function RoomLabel({ position, name, area, height }: { position: [number, number, number]; name: string; area: string; height: number }) {
  const { material, aspect } = useMemo(() => {
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d")!;
    const titleFont = "600 44px system-ui, sans-serif";
    const areaFont = "400 34px system-ui, sans-serif";
    ctx.font = titleFont;
    let w = ctx.measureText(name).width;
    ctx.font = areaFont;
    w = Math.max(w, ctx.measureText(area).width);
    canvas.width = Math.ceil(w) + 56;
    canvas.height = 128;
    ctx.fillStyle = "rgba(13, 17, 24, 0.86)";
    ctx.beginPath();
    ctx.roundRect(0, 0, canvas.width, canvas.height, 22);
    ctx.fill();
    ctx.textAlign = "center";
    ctx.fillStyle = "#ffffff";
    ctx.font = titleFont;
    ctx.fillText(name, canvas.width / 2, 56);
    ctx.fillStyle = "#67e8f9";
    ctx.font = areaFont;
    ctx.fillText(area, canvas.width / 2, 104);
    const map = new THREE.CanvasTexture(canvas);
    map.colorSpace = THREE.SRGBColorSpace;
    return {
      material: new THREE.SpriteMaterial({ map, depthTest: false, depthWrite: false, toneMapped: false }),
      aspect: canvas.width / canvas.height,
    };
  }, [name, area]);

  useEffect(
    () => () => {
      material.map?.dispose();
      material.dispose();
    },
    [material]
  );

  return (
    <sprite position={position} scale={[height * aspect, height, 1]} material={material} renderOrder={10} raycast={() => null} />
  );
}
