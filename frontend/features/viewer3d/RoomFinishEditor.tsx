"use client";

import React from "react";
import type { FloorMaterial, ModelCustomization, RoomFinish } from "@/types/architecture";

const FLOORS: [FloorMaterial, string][] = [
  ["hardwood", "Hardwood"],
  ["tile", "Ceramic tile"],
  ["marble", "Marble"],
  ["carpet", "Carpet"],
  ["concrete", "Concrete"],
];

/** Floor, wall and ceiling finishes of one room. Whatever is not set follows the whole house. */
export default function RoomFinishEditor({
  roomId,
  customization,
  onChange,
}: {
  roomId: string;
  customization: ModelCustomization;
  onChange: (patch: Partial<ModelCustomization>) => void;
}) {
  const all = customization.room_finishes ?? {};
  const own = all[roomId] ?? {};
  const set = (patch: RoomFinish) => {
    const next = Object.fromEntries(Object.entries({ ...own, ...patch }).filter(([, v]) => v)) as RoomFinish;
    const rest = { ...all };
    delete rest[roomId];
    onChange({ room_finishes: Object.keys(next).length ? { ...rest, [roomId]: next } : rest });
  };
  const colors = [
    ["floor_color", "Floor", customization.floor_color],
    ["wall_color", "Walls", customization.wall_color],
    ["ceiling_color", "Ceiling", customization.ceiling_color],
  ] as const;

  return (
    <div className="mt-3 pt-3 border-t border-cyan-900/60 space-y-2.5" onClick={(e) => e.stopPropagation()}>
      <label className="block">
        <span className="text-slate-400 block mb-1">Floor in this room</span>
        <select
          value={own.floor_material ?? ""}
          onChange={(e) => set({ floor_material: (e.target.value || null) as FloorMaterial | null })}
          className="w-full px-2 py-1.5 rounded-lg bg-[#090c11] border border-slate-700 text-white"
        >
          <option value="">Same as the house</option>
          {FLOORS.map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <div className="grid grid-cols-3 gap-2">
        {colors.map(([key, label, house]) => (
          <label key={key} className="block">
            <span className="text-slate-400 block mb-1">{label}</span>
            <input
              type="color"
              aria-label={`${label} colour in this room`}
              value={own[key] ?? house}
              onChange={(e) => set({ [key]: e.target.value })}
              className={`w-full h-7 rounded bg-slate-900 border cursor-pointer ${own[key] ? "border-cyan-500" : "border-slate-700"}`}
            />
          </label>
        ))}
      </div>
      {Object.keys(own).length > 0 && (
        <button
          onClick={() => set({ floor_material: null, floor_color: null, wall_color: null, ceiling_color: null })}
          className="text-cyan-400 hover:underline"
        >
          Use the finishes of the house
        </button>
      )}
    </div>
  );
}
