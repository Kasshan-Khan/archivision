"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Building2, List, Loader2, Play, Square, X } from "lucide-react";
import ModelToolbar from "@/features/present/ModelToolbar";
import HouseScene, { type TourPlayback } from "@/features/viewer3d/HouseScene";
import WalkPad from "@/features/viewer3d/WalkPad";
import { api } from "@/lib/api";
import { planTour } from "@/lib/tour";
import { formatArea } from "@/lib/units";
import { DEFAULT_VIEW, type View3DSettings } from "@/stores/useProjectStore";
import type { SharedModel } from "@/types/architecture";

/** What a visitor with a read-only link sees. */
export default function SharedView({ token }: { token: string }) {
  const [model, setModel] = useState<SharedModel | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View3DSettings>({ ...DEFAULT_VIEW, backdrop: "sky", showRoof: true });
  const [playback, setPlayback] = useState<TourPlayback | null>(null);
  const [caption, setCaption] = useState("");
  const [showRooms, setShowRooms] = useState(false);
  const change = useCallback((patch: Partial<View3DSettings>) => setView((v) => ({ ...v, ...patch })), []);

  useEffect(() => {
    let active = true;
    api
      .getShared(token)
      .then((m) => active && setModel(m))
      .catch((err) => active && setError(err instanceof Error ? err.message : "The model could not be loaded"));
    return () => {
      active = false;
    };
  }, [token]);

  if (!model) {
    return (
      <main className="h-dvh flex flex-col items-center justify-center gap-3 bg-[#090c11] text-slate-300 text-sm p-6 text-center">
        {error ? (
          <>
            <Building2 className="w-8 h-8 text-slate-600" />
            {error}
          </>
        ) : (
          <span className="flex items-center gap-2">
            <Loader2 className="w-5 h-5 animate-spin text-cyan-400" /> Loading the house…
          </span>
        )}
      </main>
    );
  }

  const { scene, customization, units } = model;
  const rooms = scene.floors.filter((f) => (f.area_sqm ?? 0) > 0);
  const startTour = () => {
    const tour = planTour(scene, customization.furniture, { outside: true, inside: true });
    if (tour) setPlayback({ tour, playing: true });
  };

  return (
    <main className="relative h-dvh overflow-hidden bg-[#090d14]">
      <HouseScene
        scene={scene}
        customization={customization}
        units={units}
        view3d={
          playback
            ? { ...view, firstPerson: true, showRoof: true, cutaway: false, backdrop: "sky", selectedRoomId: null }
            : view
        }
        playback={playback && { ...playback, onPose: (p) => setCaption(p.caption), onEnd: () => setPlayback(null) }}
        onSelectRoom={(id) => change({ selectedRoomId: id })}
      />

      <header className="absolute top-3 left-3 right-3 z-10 flex flex-wrap items-start justify-between gap-2 pointer-events-none [&>*]:pointer-events-auto">
        <div className="px-3.5 py-2 rounded-lg bg-[#0d1118]/90 border border-slate-700/80 backdrop-blur">
          <h1 className="text-sm font-semibold text-white">{model.name}</h1>
          <p className="text-[11px] text-slate-400">
            {scene.num_floors} {scene.num_floors === 1 ? "floor" : "floors"} ·{" "}
            {formatArea(rooms.reduce((s, r) => s + (r.area_sqm ?? 0), 0), units)}
            {model.scale_source === "estimated" && " (sizes are estimated)"}
          </p>
        </div>
        {!playback && (
          <ModelToolbar scene={scene} view={view} onChange={change}>
            <button
              onClick={() => setShowRooms((s) => !s)}
              aria-pressed={showRooms}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-medium bg-[#0d1118]/90 border border-slate-700/80 text-slate-200"
            >
              <List className="w-3.5 h-3.5" /> Rooms
            </button>
            <button
              onClick={startTour}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950"
            >
              <Play className="w-3.5 h-3.5" /> Tour
            </button>
          </ModelToolbar>
        )}
      </header>

      {playback && (
        <div className="absolute bottom-4 left-4 right-4 z-10 flex items-center justify-between gap-3">
          <span className={`px-3.5 py-2 rounded-lg bg-[#0d1118]/85 text-sm font-semibold text-white ${caption ? "" : "invisible"}`}>{caption}</span>
          <button
            onClick={() => setPlayback(null)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#0d1118]/90 border border-slate-600 text-xs font-medium text-white"
          >
            <Square className="w-3.5 h-3.5" /> Stop the tour
          </button>
        </div>
      )}

      {view.firstPerson && !playback && (
        <>
          <WalkPad />
          <p className="absolute bottom-4 right-4 z-10 px-3.5 py-2 rounded-lg bg-[#0d1118]/90 border border-slate-700 text-xs text-slate-300 pointer-coarse:hidden">
            WASD or arrow keys to walk · drag to look around
          </p>
        </>
      )}

      {showRooms && !playback && (
        <aside className="absolute top-28 right-3 bottom-3 z-10 w-64 max-w-[80vw] overflow-y-auto rounded-xl bg-[#0d1118]/95 border border-slate-700 p-3 text-xs">
          <div className="flex items-center justify-between mb-2">
            <h2 className="font-semibold text-white">Rooms</h2>
            <button onClick={() => setShowRooms(false)} aria-label="Close the room list" className="p-1 text-slate-400 hover:text-white">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
          {rooms.map((r) => (
            <button
              key={r.id}
              onClick={() => change({ selectedRoomId: view.selectedRoomId === r.room_id ? null : r.room_id, showRoof: false })}
              className={`w-full flex justify-between gap-2 px-2.5 py-2 rounded-lg text-left ${
                view.selectedRoomId === r.room_id ? "bg-cyan-500/20 text-cyan-200" : "text-slate-300 hover:bg-slate-800/60"
              }`}
            >
              <span>
                {r.name}
                {scene.num_floors > 1 && <span className="text-slate-500"> · floor {r.floor + 1}</span>}
              </span>
              <span className="font-mono">{formatArea(r.area_sqm ?? 0, units)}</span>
            </button>
          ))}
        </aside>
      )}
    </main>
  );
}
