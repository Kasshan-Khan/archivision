"use client";

import React from "react";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp } from "lucide-react";

const send = (type: "keydown" | "keyup", code: string) => window.dispatchEvent(new KeyboardEvent(type, { code }));

/** Walking buttons for touch screens, where there is no keyboard. */
export default function WalkPad() {
  const button = (code: string, label: string, Icon: typeof ArrowUp, place: string) => (
    <button
      aria-label={label}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        send("keydown", code);
      }}
      onPointerUp={() => send("keyup", code)}
      onPointerCancel={() => send("keyup", code)}
      onContextMenu={(e) => e.preventDefault()}
      className={`${place} w-12 h-12 rounded-full bg-[#0d1118]/80 border border-slate-600 text-white flex items-center justify-center touch-none select-none`}
    >
      <Icon className="w-5 h-5" />
    </button>
  );
  return (
    <div className="absolute bottom-16 left-4 z-10 hidden pointer-coarse:grid grid-cols-3 gap-1.5">
      {button("KeyW", "Walk forward", ArrowUp, "col-start-2")}
      {button("KeyA", "Step left", ArrowLeft, "col-start-1 row-start-2")}
      {button("KeyS", "Walk back", ArrowDown, "col-start-2 row-start-2")}
      {button("KeyD", "Step right", ArrowRight, "col-start-3 row-start-2")}
    </div>
  );
}
