"use client";

import React from "react";
import { Footprints, Home, Scissors, Tag } from "lucide-react";
import type { View3DSettings } from "@/stores/useProjectStore";
import type { Scene3DData } from "@/types/architecture";

const box = "bg-[#0d1118]/90 border border-slate-700/80 backdrop-blur text-slate-200";

/** The viewing controls that need no editor: roof, cut, labels, floors, background and walking. */
export default function ModelToolbar({
  scene,
  view,
  onChange,
  walking = true,
  children,
}: {
  scene: Scene3DData;
  view: View3DSettings;
  onChange: (patch: Partial<View3DSettings>) => void;
  walking?: boolean;
  children?: React.ReactNode;
}) {
  const toggle = (on: boolean, label: string, Icon: typeof Home, patch: Partial<View3DSettings>) => (
    <button
      aria-pressed={on}
      onClick={() => onChange(patch)}
      className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-medium ${on ? "bg-cyan-500 text-slate-950" : box}`}
    >
      <Icon className="w-3.5 h-3.5" />
      {label}
    </button>
  );
  return (
    <div className="flex flex-wrap items-center gap-2">
      {walking && toggle(view.firstPerson, "Walk through", Footprints, { firstPerson: !view.firstPerson })}
      {toggle(view.showRoof, "Roof", Home, { showRoof: !view.showRoof, cutaway: false })}
      {toggle(view.cutaway, "Dollhouse", Scissors, { cutaway: !view.cutaway, firstPerson: false })}
      {toggle(view.showLabels, "Room names", Tag, { showLabels: !view.showLabels })}
      {scene.num_floors > 1 && (
        <select
          aria-label="Floor"
          value={String(view.visibleFloor)}
          onChange={(e) => onChange({ visibleFloor: e.target.value === "all" ? "all" : Number(e.target.value) })}
          className={`px-2.5 py-2 rounded-lg text-xs ${box}`}
        >
          <option value="all">All floors</option>
          {Array.from({ length: scene.num_floors }, (_, f) => (
            <option key={f} value={f}>
              Floor {f + 1}
            </option>
          ))}
        </select>
      )}
      <select
        aria-label="Background"
        value={view.backdrop}
        onChange={(e) => onChange({ backdrop: e.target.value as View3DSettings["backdrop"] })}
        className={`px-2.5 py-2 rounded-lg text-xs ${box}`}
      >
        <option value="sky">Sky & lawn</option>
        <option value="white">White</option>
        <option value="dark">Dark</option>
      </select>
      {children}
    </div>
  );
}
