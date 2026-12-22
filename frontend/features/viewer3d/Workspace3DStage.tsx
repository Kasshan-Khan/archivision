"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  Armchair,
  Calculator,
  Camera,
  ClipboardCheck,
  Download,
  Eye,
  EyeOff,
  Footprints,
  Home,
  Layers,
  Lamp,
  Loader2,
  Maximize,
  Minimize,
  Palette,
  Plus,
  Presentation,
  RotateCcw,
  RotateCw,
  Save,
  Scissors,
  Sparkles,
  Sun,
  Tag,
  Trash2,
} from "lucide-react";
import DiagnosticsModal from "@/components/DiagnosticsModal";
import PresentPanel from "@/features/present/PresentPanel";
import HouseScene, { type Studio, type TourPlayback } from "@/features/viewer3d/HouseScene";
import ChecksPanel from "@/features/viewer3d/ChecksPanel";
import ExportPanel from "@/features/viewer3d/ExportPanel";
import QuantitiesPanel from "@/features/viewer3d/QuantitiesPanel";
import RoomFinishEditor from "@/features/viewer3d/RoomFinishEditor";
import WalkPad from "@/features/viewer3d/WalkPad";
import { api, type ExportFormat, type PaperSize } from "@/lib/api";
import { pointInPolygon } from "@/lib/collision";
import { downloadBlob, fileName } from "@/lib/download";
import { sunPosition, type SunStudy } from "@/lib/sun";
import { useProjectStore, type View3DSettings } from "@/stores/useProjectStore";
import { formatArea } from "@/lib/units";
import type {
  FurnitureItem,
  FurnitureKind,
  ModelCustomization,
} from "@/types/architecture";

const FURNITURE_CATALOG: { kind: FurnitureKind; label: string; dims: [number, number, number] }[] = [
  { kind: "double_bed", label: "Double Bed", dims: [1.65, 1.0, 2.05] },
  { kind: "single_bed", label: "Single Bed", dims: [1.05, 0.95, 2.0] },
  { kind: "wardrobe", label: "Wardrobe", dims: [1.35, 2.05, 0.58] },
  { kind: "nightstand", label: "Nightstand", dims: [0.48, 0.55, 0.44] },
  { kind: "sofa", label: "Sofa", dims: [2.1, 0.85, 0.92] },
  { kind: "armchair", label: "Armchair", dims: [0.85, 0.85, 0.85] },
  { kind: "coffee_table", label: "Coffee Table", dims: [1.05, 0.42, 0.6] },
  { kind: "tv_unit", label: "TV Unit", dims: [1.6, 1.15, 0.44] },
  { kind: "bookshelf", label: "Bookshelf", dims: [1.0, 1.9, 0.36] },
  { kind: "kitchen_counter", label: "Kitchen Counter", dims: [2.0, 1.08, 0.64] },
  { kind: "stove", label: "Stove", dims: [0.75, 0.92, 0.64] },
  { kind: "refrigerator", label: "Refrigerator", dims: [0.78, 1.88, 0.72] },
  { kind: "dining_table", label: "Dining Table", dims: [1.5, 0.76, 0.9] },
  { kind: "dining_chair", label: "Dining Chair", dims: [0.46, 0.86, 0.48] },
  { kind: "toilet", label: "Toilet", dims: [0.44, 0.78, 0.68] },
  { kind: "washbasin", label: "Washbasin", dims: [0.72, 1.25, 0.48] },
  { kind: "shower", label: "Shower", dims: [0.9, 2.1, 0.9] },
  { kind: "bathtub", label: "Bathtub", dims: [1.65, 0.58, 0.76] },
  { kind: "desk", label: "Study Desk", dims: [1.3, 0.76, 0.65] },
  { kind: "chair", label: "Chair", dims: [0.52, 0.88, 0.52] },
  { kind: "plant", label: "Indoor Plant", dims: [0.42, 0.95, 0.42] },
];

/** What a tour always shows, whatever was hidden while working. */
const TOUR_VIEW: Partial<View3DSettings> = {
  mode: "realistic",
  cameraMode: "perspective",
  firstPerson: true,
  showWalls: true,
  showRoof: true,
  cutaway: false,
  backdrop: "sky",
  selectedRoomId: null,
  isolatedRoomId: null,
  selectedFurnitureId: null,
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function SunStudyControls({ sun, onChange }: { sun: SunStudy; onChange: (patch: Partial<SunStudy>) => void }) {
  const pos = sunPosition(sun);
  const h = Math.floor(sun.hour);
  const time = `${String(h).padStart(2, "0")}:${String(Math.round((sun.hour - h) * 60)).padStart(2, "0")}`;
  const field = "w-full px-2 py-1.5 rounded-lg bg-[#090c11] border border-slate-700 text-white";
  return (
    <div className="space-y-2.5 pt-3 border-t border-slate-800/80">
      <label className="flex items-center justify-between cursor-pointer">
        <span className="font-semibold text-slate-300 uppercase tracking-wider text-[11px]">Sun study</span>
        <input type="checkbox" checked={sun.enabled} onChange={(e) => onChange({ enabled: e.target.checked })} className="accent-cyan-500" />
      </label>
      {sun.enabled && (
        <>
          <label className="block">
            <span className="text-slate-400 flex justify-between mb-1">
              Solar time <span className="font-mono text-white">{time}</span>
            </span>
            <input
              type="range"
              min={4}
              max={20}
              step={0.25}
              value={sun.hour}
              onChange={(e) => onChange({ hour: Number(e.target.value) })}
              className="w-full accent-cyan-500"
            />
          </label>
          <div className="grid grid-cols-3 gap-2">
            <label>
              <span className="text-slate-400 block mb-1">21st of</span>
              <select value={sun.month} onChange={(e) => onChange({ month: Number(e.target.value) })} className={field}>
                {MONTHS.map((m, i) => (
                  <option key={m} value={i + 1}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span className="text-slate-400 block mb-1">Latitude °</span>
              <input
                type="number"
                min={-66}
                max={66}
                value={sun.latitude}
                onChange={(e) => onChange({ latitude: Math.max(-90, Math.min(90, Number(e.target.value))) })}
                className={field}
              />
            </label>
            <label title="Compass direction that the top edge of the plan faces. 0 = north, 90 = east">
              <span className="text-slate-400 block mb-1">Plan top °</span>
              <input
                type="number"
                step={15}
                value={sun.planTopBearing}
                onChange={(e) => onChange({ planTopBearing: Number(e.target.value) })}
                className={field}
              />
            </label>
          </div>
          <p className="text-[10px] text-slate-500">
            {pos.elevationDeg > 0
              ? `Sun ${pos.elevationDeg.toFixed(0)}° above the horizon, bearing ${pos.azimuthDeg.toFixed(0)}°.`
              : "The sun is below the horizon."}{" "}
            Set your latitude and which way the plan faces. South latitudes are negative.
          </p>
        </>
      )}
    </div>
  );
}

export default function Workspace3DStage() {
  const {
    project,
    iar,
    scene,
    customization,
    view3d,
    setCustomization,
    updateView3D,
    triggerCameraPreset,
    saveCustomization,
    customizationDirty,
  } = useProjectStore();

  const viewportRef = useRef<HTMLDivElement>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [showDiagnostics, setShowDiagnostics] = useState(false);
  const [rightTab, setRightTab] = useState<
    "customize" | "furniture" | "rooms" | "quantities" | "checks" | "present" | "export"
  >("customize");
  const [saving, setSaving] = useState(false);
  const [populating, setPopulating] = useState(false);
  const [addKind, setAddKind] = useState<FurnitureKind>("sofa");
  const studio = useRef<Studio | null>(null);
  const setStudio = useCallback((s: Studio | null) => {
    studio.current = s;
  }, []);
  const [playback, setPlayback] = useState<TourPlayback | null>(null);
  const [caption, setCaption] = useState("");
  const [exporting, setExporting] = useState<ExportFormat | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);

  useEffect(() => {
    const onChange = () => setIsFullscreen(document.fullscreenElement === viewportRef.current);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  // Warn before leaving with unsaved styling / furniture changes
  useEffect(() => {
    if (!customizationDirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [customizationDirty]);

  // Furniture edits can be undone; style changes are simple to set back by hand
  const furnitureHistory = useRef<FurnitureItem[][]>([]);
  const [canUndo, setCanUndo] = useState(false);
  const setFurniture = useCallback((next: FurnitureItem[], extra: Partial<ModelCustomization> = {}) => {
    const cur = useProjectStore.getState().customization;
    furnitureHistory.current = [...furnitureHistory.current.slice(-49), cur.furniture];
    setCanUndo(true);
    useProjectStore.getState().setCustomization({ ...cur, ...extra, furniture: next });
  }, []);
  const undoFurniture = useCallback(() => {
    const prev = furnitureHistory.current.pop();
    if (!prev) return;
    setCanUndo(furnitureHistory.current.length > 0);
    const cur = useProjectStore.getState().customization;
    useProjectStore.getState().setCustomization({ ...cur, furniture: prev });
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && ["INPUT", "SELECT", "TEXTAREA"].includes(t.tagName)) return;
      const { view3d: view, customization: cur, updateView3D: update } = useProjectStore.getState();
      if (view.firstPerson) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        undoFurniture();
        return;
      }
      const id = view.selectedFurnitureId;
      if (!id || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "Delete" || e.key === "Backspace") {
        e.preventDefault();
        setFurniture(cur.furniture.filter((f) => f.id !== id));
        update({ selectedFurnitureId: null });
      } else if (e.key.toLowerCase() === "r") {
        const step = (e.shiftKey ? Math.PI : -Math.PI) / 4;
        setFurniture(cur.furniture.map((f) => (f.id === id ? { ...f, rotation_y: f.rotation_y + step } : f)));
      } else if (e.key === "Escape") {
        update({ selectedFurnitureId: null });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setFurniture, undoFurniture]);

  if (!project || !scene) {
    return (
      <div className="p-12 text-center text-slate-400 text-sm">
        No 3D model yet. Review the 2D plan, then generate the model from the Configure step.
      </div>
    );
  }

  const updateCustom = (patch: Partial<ModelCustomization>) => {
    setCustomization({ ...customization, ...patch });
  };

  const units = iar?.config.units ?? "meters";

  const handleSaveCustomization = async () => {
    setSaving(true);
    try {
      await saveCustomization(project.id);
    } finally {
      setSaving(false);
    }
  };

  const handleAutoFurniture = async () => {
    if (
      customization.furniture.length > 0 &&
      !window.confirm("Replace the current furniture with an automatic layout for every room?")
    ) {
      return;
    }
    setPopulating(true);
    setPanelError(null);
    try {
      const res = await api.autoPopulateFurniture(project.id);
      setFurniture(res.furniture, {
        furniture_origin: res.furniture_origin ?? customization.furniture_origin ?? null,
      });
    } catch (err) {
      setPanelError(err instanceof Error ? err.message : "Automatic furnishing failed");
    } finally {
      setPopulating(false);
    }
  };

  const handleMoveFurniture = (id: string, x: number, z: number) => {
    const item = customization.furniture.find((f) => f.id === id);
    if (!item) return;
    const floorOf = (roomId: string) =>
      Math.min(...scene.floors.filter((f) => f.room_id === roomId).map((f) => f.floor), scene.num_floors - 1);
    const level = floorOf(item.room_id);
    const [ox, oz] = scene.center_offset;
    // Dropping an item in another room of the same storey reassigns it
    const room = iar?.rooms.find((r) => floorOf(r.id) === level && pointInPolygon(x + ox, z + oz, r.polygon));
    setFurniture(
      customization.furniture.map((f) =>
        f.id === id ? { ...f, room_id: room?.id ?? f.room_id, position: [x, f.position[1], z] } : f
      )
    );
  };

  const handleScreenshot = () => {
    const canvas = viewportRef.current?.querySelector("canvas");
    canvas?.toBlob((blob) => blob && downloadBlob(blob, `${fileName(project.name)}_view.png`), "image/png");
  };

  /** Exports are built from the saved project, so save pending style/furniture edits first. */
  const handleExport = async (fmt: ExportFormat, paper?: PaperSize) => {
    setExporting(fmt);
    setPanelError(null);
    try {
      if (fmt !== "preview" && !(await saveCustomization(project.id))) {
        setPanelError("Could not save your latest changes, so the export was cancelled.");
        return;
      }
      const a = document.createElement("a");
      a.href = api.exportUrl(project.id, fmt, paper);
      a.download = "";
      document.body.appendChild(a);
      a.click();
      a.remove();
    } finally {
      setExporting(null);
    }
  };

  // Floors above the configured number keep their plan but are not built
  const builtRooms = (iar?.rooms ?? []).filter((r) => r.floor < (iar?.config.num_floors ?? 1));

  const handleAddFurniture = () => {
    const spec = FURNITURE_CATALOG.find((c) => c.kind === addKind) || FURNITURE_CATALOG[0];
    const targetRoom =
      builtRooms.find((r) => r.id === view3d.selectedRoomId) || builtRooms[0];
    let pos: [number, number, number] = [0, 0, 0];
    if (targetRoom && targetRoom.polygon.length >= 3) {
      // Area-weighted centroid so L-shaped rooms get a sensible spot
      let a = 0, cx = 0, cz = 0;
      const poly = targetRoom.polygon;
      for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
        const f = poly[j][0] * poly[i][1] - poly[i][0] * poly[j][1];
        a += f;
        cx += (poly[j][0] + poly[i][0]) * f;
        cz += (poly[j][1] + poly[i][1]) * f;
      }
      if (Math.abs(a) > 1e-9) {
        pos = [
          Number((cx / (3 * a) - scene.center_offset[0]).toFixed(2)),
          0,
          Number((cz / (3 * a) - scene.center_offset[1]).toFixed(2)),
        ];
      }
    }
    const newItem: FurnitureItem = {
      id: `furn_user_${Date.now().toString(36)}`,
      room_id: targetRoom?.id || "room_1",
      kind: spec.kind,
      position: pos,
      rotation_y: 0,
      dimensions: spec.dims,
    };
    setFurniture([...customization.furniture, newItem], {
      furniture_origin: customization.furniture_origin ?? scene.center_offset,
    });
    updateView3D({ selectedFurnitureId: newItem.id });
    setRightTab("furniture");
  };

  const toggleFullscreen = async () => {
    if (!viewportRef.current) return;
    try {
      if (!document.fullscreenElement) await viewportRef.current.requestFullscreen();
      else await document.exitFullscreen();
    } catch {
      // Fullscreen can be refused by the browser (e.g. inside an iframe); nothing to do
    }
  };

  const selectedRoom = iar?.rooms.find((r) => r.id === view3d.selectedRoomId);
  const selectedFurn = customization.furniture.find(
    (f) => f.id === view3d.selectedFurnitureId
  );

  return (
    <div className="flex h-full min-h-0 overflow-hidden">
      {/* Main 3D Viewport */}
      <div
        ref={viewportRef}
        className="flex-1 relative bg-[#090d14] overflow-hidden"
      >
        <HouseScene
          scene={scene}
          customization={customization}
          view3d={playback ? { ...view3d, ...TOUR_VIEW } : view3d}
          units={units}
          onStudio={setStudio}
          playback={
            playback && { ...playback, onPose: (p) => setCaption(p.caption), onEnd: () => setPlayback(null) }
          }
          onMoveFurniture={handleMoveFurniture}
          onSelectRoom={(rid) => updateView3D({ selectedRoomId: rid })}
          onSelectFurniture={(fid) => {
            updateView3D({ selectedFurnitureId: fid });
            if (fid) setRightTab("furniture");
          }}
        />

        {playback?.playing && (
          <div className="absolute bottom-4 left-4 right-4 z-20 flex items-center justify-between gap-3">
            <span className={`px-3.5 py-2 rounded-lg bg-[#0d1118]/85 text-sm font-semibold text-white ${caption ? "" : "invisible"}`}>{caption}</span>
            <button
              onClick={() => setPlayback(null)}
              className="px-3.5 py-2 rounded-lg bg-[#0d1118]/90 border border-slate-600 text-xs font-medium text-white hover:border-cyan-400"
            >
              Stop the tour
            </button>
          </div>
        )}

        {/* Top-Left Mode & Camera Bar */}
        <div className="absolute top-3 left-3 z-10 flex flex-wrap items-center gap-2 max-w-[calc(55%-1rem)]">
          <div className="flex rounded-lg bg-[#0d1118]/90 border border-slate-700/80 p-0.5 backdrop-blur">
            <button
              onClick={() => updateView3D({ mode: "structural" })}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${
                view3d.mode === "structural"
                  ? "bg-cyan-500 text-slate-950 font-semibold"
                  : "text-slate-300 hover:text-white"
              }`}
            >
              Structural
            </button>
            <button
              onClick={() => updateView3D({ mode: "realistic" })}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${
                view3d.mode === "realistic"
                  ? "bg-cyan-500 text-slate-950 font-semibold"
                  : "text-slate-300 hover:text-white"
              }`}
            >
              Realistic
            </button>
          </div>

          <div className="flex rounded-lg bg-[#0d1118]/90 border border-slate-700/80 p-0.5 backdrop-blur">
            <button
              onClick={() =>
                updateView3D({ cameraMode: "perspective", firstPerson: false })
              }
              className={`px-2.5 py-1.5 rounded-md text-xs font-medium ${
                view3d.cameraMode === "perspective" && !view3d.firstPerson
                  ? "bg-slate-700 text-white"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              Perspective
            </button>
            <button
              onClick={() =>
                updateView3D({ cameraMode: "orthographic", firstPerson: false })
              }
              className={`px-2.5 py-1.5 rounded-md text-xs font-medium ${
                view3d.cameraMode === "orthographic" && !view3d.firstPerson
                  ? "bg-slate-700 text-white"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              Ortho
            </button>
          </div>

          <div className="flex rounded-lg bg-[#0d1118]/90 border border-slate-700/80 p-0.5 backdrop-blur">
            {(["isometric", "top", "front", "side"] as const).map((preset) => (
              <button
                key={preset}
                onClick={() => {
                  updateView3D({ firstPerson: false });
                  triggerCameraPreset(preset);
                }}
                className={`px-2.5 py-1.5 rounded-md text-xs capitalize ${
                  view3d.cameraPreset === preset && !view3d.firstPerson
                    ? "bg-slate-700 text-cyan-300 font-medium"
                    : "text-slate-400 hover:text-white"
                }`}
              >
                {preset}
              </button>
            ))}
            <button
              onClick={() => {
                updateView3D({ firstPerson: false });
                triggerCameraPreset("isometric");
              }}
              title="Reset Camera"
              className="px-2 py-1.5 rounded-md text-slate-400 hover:text-white"
            >
              <RotateCcw className="w-3.5 h-3.5" />
            </button>
          </div>

          <button
            onClick={() => updateView3D({ firstPerson: !view3d.firstPerson })}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border backdrop-blur transition ${
              view3d.firstPerson
                ? "bg-emerald-500/20 border-emerald-400 text-emerald-200"
                : "bg-[#0d1118]/90 border-slate-700/80 text-slate-300 hover:text-white"
            }`}
          >
            <Footprints className="w-3.5 h-3.5" />
            Walkthrough
          </button>
        </div>

        {/* Top-Right Visibility, Diagnostics & Fullscreen Controls */}
        <div className="absolute top-3 right-3 z-10 flex flex-wrap items-center justify-end gap-2 max-w-[calc(45%-1rem)]">
          <button
            onClick={() => setShowDiagnostics(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border bg-[#0d1118]/90 border-slate-700/80 text-cyan-300 hover:border-cyan-500 backdrop-blur"
          >
            <Activity className="w-3.5 h-3.5" />
            Diagnostics
          </button>

          <button
            onClick={() => updateView3D({ cutaway: !view3d.cutaway })}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border backdrop-blur transition ${
              view3d.cutaway
                ? "bg-amber-500/20 border-amber-400 text-amber-200"
                : "bg-[#0d1118]/90 border-slate-700/80 text-slate-300 hover:text-white"
            }`}
          >
            <Scissors className="w-3.5 h-3.5" />
            Dollhouse
          </button>

          <button
            onClick={() => updateView3D({ showRoof: !view3d.showRoof })}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border backdrop-blur transition ${
              view3d.showRoof
                ? "bg-cyan-500/20 border-cyan-400 text-cyan-200"
                : "bg-[#0d1118]/90 border-slate-700/80 text-slate-300 hover:text-white"
            }`}
          >
            <Home className="w-3.5 h-3.5" />
            Roof
          </button>

          <button
            onClick={() => updateView3D({ showWalls: !view3d.showWalls })}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border backdrop-blur transition ${
              view3d.showWalls
                ? "bg-[#0d1118]/90 border-slate-700/80 text-slate-300"
                : "bg-rose-950/70 border-rose-700 text-rose-200"
            }`}
          >
            {view3d.showWalls ? (
              <Eye className="w-3.5 h-3.5" />
            ) : (
              <EyeOff className="w-3.5 h-3.5" />
            )}
            Walls
          </button>

          <button
            onClick={() => updateView3D({ showCeilings: !view3d.showCeilings })}
            title="Show ceilings (always shown in walkthrough)"
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border backdrop-blur transition ${
              view3d.showCeilings
                ? "bg-cyan-500/20 border-cyan-400 text-cyan-200"
                : "bg-[#0d1118]/90 border-slate-700/80 text-slate-300 hover:text-white"
            }`}
          >
            <Lamp className="w-3.5 h-3.5" />
            Ceilings
          </button>

          <button
            onClick={() => updateView3D({ showLabels: !view3d.showLabels })}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border backdrop-blur transition ${
              view3d.showLabels
                ? "bg-cyan-500/20 border-cyan-400 text-cyan-200"
                : "bg-[#0d1118]/90 border-slate-700/80 text-slate-300 hover:text-white"
            }`}
          >
            <Tag className="w-3.5 h-3.5" />
            Labels
          </button>

          {scene.num_floors > 1 && (
            <select
              value={String(view3d.visibleFloor)}
              onChange={(e) =>
                updateView3D({
                  visibleFloor:
                    e.target.value === "all" ? "all" : Number(e.target.value),
                })
              }
              className="px-2.5 py-1.5 rounded-lg text-xs bg-[#0d1118]/90 border border-slate-700/80 text-slate-200 outline-none"
            >
              <option value="all">All Floors ({scene.num_floors})</option>
              {Array.from({ length: scene.num_floors }).map((_, idx) => (
                <option key={idx} value={idx}>
                  Floor {idx + 1}
                </option>
              ))}
            </select>
          )}

          <button
            onClick={handleScreenshot}
            title="Save this view as a PNG image"
            aria-label="Save screenshot"
            className="p-2 rounded-lg bg-[#0d1118]/90 border border-slate-700/80 text-slate-300 hover:text-white backdrop-blur"
          >
            <Camera className="w-3.5 h-3.5" />
          </button>

          <button
            onClick={toggleFullscreen}
            title="Toggle Fullscreen"
            className="p-2 rounded-lg bg-[#0d1118]/90 border border-slate-700/80 text-slate-300 hover:text-white backdrop-blur"
          >
            {isFullscreen ? (
              <Minimize className="w-3.5 h-3.5" />
            ) : (
              <Maximize className="w-3.5 h-3.5" />
            )}
          </button>
        </div>

        {/* First-person hint */}
        {view3d.firstPerson && !playback && <WalkPad />}
        {view3d.firstPerson && !playback && (
          <div className="absolute bottom-4 right-4 z-10 px-3.5 py-2 rounded-lg bg-[#0d1118]/90 border border-emerald-500/50 text-xs text-emerald-200 backdrop-blur">
            WASD / arrow keys to walk (Shift to hurry) · drag to look around{scene.staircases.length > 0 && scene.num_floors > 1 ? " · walk onto the stairs to change floor" : ""}
          </div>
        )}

        {scene.roof.note && view3d.showRoof && !view3d.firstPerson && !playback && (
          <div className="absolute bottom-4 right-4 z-10 max-w-sm px-3.5 py-2 rounded-lg bg-[#0d1118]/90 border border-amber-500/50 text-xs text-amber-200 backdrop-blur">
            {scene.roof.note}
          </div>
        )}

        {/* Selected Room Floating Pill */}
        {selectedRoom && (
          <div className="absolute bottom-4 left-4 z-10 px-4 py-2.5 rounded-xl bg-[#0d1118]/95 border border-cyan-500/50 backdrop-blur shadow-xl flex items-center gap-4 text-xs">
            <div>
              <div className="font-semibold text-white">{selectedRoom.name}</div>
              <div className="text-slate-400">
                {selectedRoom.room_type.replace("_", " ")} · {formatArea(selectedRoom.area_sqm, units)}
              </div>
            </div>
            <button
              onClick={() =>
                updateView3D({
                  isolatedRoomId:
                    view3d.isolatedRoomId === selectedRoom.id
                      ? null
                      : selectedRoom.id,
                })
              }
              className="px-2.5 py-1 rounded bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 font-medium"
            >
              {view3d.isolatedRoomId === selectedRoom.id
                ? "Show All Rooms"
                : "Isolate Room"}
            </button>
            <button
              onClick={() =>
                updateView3D({ selectedRoomId: null, isolatedRoomId: null })
              }
              className="text-slate-400 hover:text-white underline"
            >
              Clear
            </button>
          </div>
        )}
      </div>

      {/* Right Customization, Furniture, Rooms & Export Sidebar */}
      <aside className="w-88 min-h-0 border-l border-slate-800 bg-[#0d1118] flex flex-col shrink-0">
        <div className="grid grid-cols-7 border-b border-slate-800 text-[10px] font-medium">
          {[
            { id: "customize" as const, icon: Palette, label: "Style" },
            { id: "furniture" as const, icon: Armchair, label: "Furniture" },
            { id: "rooms" as const, icon: Layers, label: "Rooms" },
            { id: "quantities" as const, icon: Calculator, label: "Costs" },
            { id: "checks" as const, icon: ClipboardCheck, label: "Checks" },
            { id: "present" as const, icon: Presentation, label: "Present" },
            { id: "export" as const, icon: Download, label: "Export" },
          ].map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                onClick={() => setRightTab(t.id)}
                className={`py-3 flex flex-col items-center justify-center gap-1 border-b-2 transition ${
                  rightTab === t.id
                    ? "border-cyan-400 text-cyan-300 bg-slate-900/50"
                    : "border-transparent text-slate-400 hover:text-white"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{t.label}</span>
              </button>
            );
          })}
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-5 text-xs">
          {rightTab === "customize" && (
            <>
              <div className="space-y-3">
                <h4 className="font-semibold text-slate-300 uppercase tracking-wider text-[11px]">
                  Walls & Exterior
                </h4>
                <div className="grid grid-cols-2 gap-2.5">
                  <label className="block">
                    <span className="text-slate-400 block mb-1">Interior Color</span>
                    <input
                      type="color"
                      value={customization.wall_color}
                      onChange={(e) => updateCustom({ wall_color: e.target.value })}
                      className="w-full h-8 rounded bg-slate-900 border border-slate-700 cursor-pointer"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-400 block mb-1">Exterior Color</span>
                    <input
                      type="color"
                      value={customization.exterior_wall_color}
                      onChange={(e) =>
                        updateCustom({ exterior_wall_color: e.target.value })
                      }
                      className="w-full h-8 rounded bg-slate-900 border border-slate-700 cursor-pointer"
                    />
                  </label>
                </div>
                <div>
                  <span className="text-slate-400 block mb-1">Wall Material</span>
                  <select
                    value={customization.wall_material}
                    onChange={(e) =>
                      updateCustom({
                        wall_material: e.target.value as ModelCustomization["wall_material"],
                      })
                    }
                    className="w-full px-2.5 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-white"
                  >
                    <option value="plaster">Matte Plaster</option>
                    <option value="brick">Architectural Brick</option>
                    <option value="concrete">Exposed Concrete</option>
                    <option value="wood_panel">Wood Paneling</option>
                  </select>
                </div>
                <label className="block">
                  <span className="text-slate-400 block mb-1">Roof Color</span>
                  <input
                    type="color"
                    value={customization.roof_color}
                    onChange={(e) => updateCustom({ roof_color: e.target.value })}
                    className="w-full h-8 rounded bg-slate-900 border border-slate-700 cursor-pointer"
                  />
                </label>
              </div>

              <div className="space-y-3 pt-3 border-t border-slate-800/80">
                <h4 className="font-semibold text-slate-300 uppercase tracking-wider text-[11px]">
                  Flooring
                </h4>
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <span className="text-slate-400 block mb-1">Floor Material</span>
                    <select
                      value={customization.floor_material}
                      onChange={(e) =>
                        updateCustom({
                          floor_material: e.target
                            .value as ModelCustomization["floor_material"],
                        })
                      }
                      className="w-full px-2 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-white"
                    >
                      <option value="hardwood">Hardwood</option>
                      <option value="tile">Ceramic Tile</option>
                      <option value="marble">Marble</option>
                      <option value="carpet">Carpet</option>
                      <option value="concrete">Concrete</option>
                    </select>
                  </div>
                  <label className="block">
                    <span className="text-slate-400 block mb-1">Ceiling Color</span>
                    <input
                      type="color"
                      value={customization.ceiling_color}
                      onChange={(e) => updateCustom({ ceiling_color: e.target.value })}
                      className="w-full h-8 rounded bg-slate-900 border border-slate-700 cursor-pointer"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-400 block mb-1">Floor Tint</span>
                    <input
                      type="color"
                      value={customization.floor_color}
                      onChange={(e) => updateCustom({ floor_color: e.target.value })}
                      className="w-full h-8 rounded bg-slate-900 border border-slate-700 cursor-pointer"
                    />
                  </label>
                </div>
              </div>

              <div className="space-y-3 pt-3 border-t border-slate-800/80">
                <h4 className="font-semibold text-slate-300 uppercase tracking-wider text-[11px]">
                  Doors & Windows
                </h4>
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <span className="text-slate-400 block mb-1">Door Style</span>
                    <select
                      value={customization.door_style}
                      onChange={(e) =>
                        updateCustom({
                          door_style: e.target.value as ModelCustomization["door_style"],
                        })
                      }
                      className="w-full px-2 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-white"
                    >
                      <option value="standard">Standard Wood</option>
                      <option value="modern_flush">Modern Flush</option>
                      <option value="paneled">Paneled</option>
                      <option value="glass">Glazed</option>
                      <option value="double">Double leaf</option>
                    </select>
                  </div>
                  <label className="block">
                    <span className="text-slate-400 block mb-1">Door Color</span>
                    <input
                      type="color"
                      value={customization.door_color}
                      onChange={(e) => updateCustom({ door_color: e.target.value })}
                      className="w-full h-8 rounded bg-slate-900 border border-slate-700 cursor-pointer"
                    />
                  </label>
                  <div>
                    <span className="text-slate-400 block mb-1">Window Style</span>
                    <select
                      value={customization.window_style}
                      onChange={(e) =>
                        updateCustom({
                          window_style: e.target.value as ModelCustomization["window_style"],
                        })
                      }
                      className="w-full px-2 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-white"
                    >
                      <option value="casement">Casement</option>
                      <option value="sliding">Sliding</option>
                      <option value="fixed">Fixed</option>
                      <option value="picture">Picture</option>
                      <option value="bay">Three-pane</option>
                    </select>
                  </div>
                  <label className="block">
                    <span className="text-slate-400 block mb-1">Window Frame</span>
                    <input
                      type="color"
                      value={customization.window_frame_color}
                      onChange={(e) => updateCustom({ window_frame_color: e.target.value })}
                      className="w-full h-8 rounded bg-slate-900 border border-slate-700 cursor-pointer"
                    />
                  </label>
                </div>
                <p className="text-[10px] text-slate-500">
                  Styles apply to every door and window. Sizes and positions come from the 2D plan.
                </p>
              </div>

              <div className="space-y-2 pt-3 border-t border-slate-800/80">
                <h4 className="font-semibold text-slate-300 uppercase tracking-wider text-[11px] flex items-center gap-1.5">
                  <Sun className="w-3.5 h-3.5 text-amber-400" />
                  Lighting Preset
                </h4>
                <div className="grid grid-cols-3 gap-1.5">
                  {(
                    [
                      { id: "daylight", label: "Daylight" },
                      { id: "warm_evening", label: "Evening" },
                      { id: "studio", label: "Studio" },
                    ] as const
                  ).map((lp) => (
                    <button
                      key={lp.id}
                      onClick={() => updateCustom({ lighting_preset: lp.id })}
                      className={`py-1.5 rounded-lg border text-xs transition ${
                        customization.lighting_preset === lp.id
                          ? "bg-cyan-500/20 border-cyan-400 text-cyan-200 font-medium"
                          : "bg-[#090c11] border-slate-800 text-slate-400 hover:text-white"
                      }`}
                    >
                      {lp.label}
                    </button>
                  ))}
                </div>
              </div>

              <SunStudyControls sun={view3d.sun} onChange={(patch) => updateView3D({ sun: { ...view3d.sun, ...patch } })} />
            </>
          )}

          {rightTab === "furniture" && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Room-Aware Furnishing
                </span>
                <button
                  onClick={undoFurniture}
                  disabled={!canUndo}
                  title="Undo furniture change (Ctrl+Z)"
                  aria-label="Undo furniture change"
                  className="ml-auto mr-1.5 p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 disabled:opacity-40"
                >
                  <RotateCcw className="w-3 h-3" />
                </button>
                <button
                  onClick={handleAutoFurniture}
                  disabled={populating}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-cyan-300 text-[11px] border border-slate-700"
                >
                  <Sparkles className="w-3 h-3" />
                  {populating ? "Placing..." : "Auto-Populate"}
                </button>
              </div>

              {panelError && rightTab === "furniture" && (
                <p className="p-2 rounded bg-rose-950/40 border border-rose-900 text-rose-200">{panelError}</p>
              )}
              <p className="text-[10px] text-slate-500 leading-relaxed">
                Drag items in the view to move them. R rotates, Delete removes, Ctrl+Z undoes, Shift gives finer
                steps. Furniture is placeholder geometry at typical real-world sizes, placed by simple rules per room
                type. Check placement against doors before relying on it.
              </p>

              {/* Add Furniture Asset */}
              <div className="p-3 rounded-xl bg-[#131822] border border-slate-800 space-y-2">
                <div className="text-[11px] font-medium text-slate-300">
                  Add 3D Asset {selectedRoom ? `to ${selectedRoom.name}` : ""}
                </div>
                <div className="flex gap-1.5">
                  <select
                    value={addKind}
                    onChange={(e) => setAddKind(e.target.value as FurnitureKind)}
                    className="flex-1 px-2 py-1.5 rounded bg-[#090c11] border border-slate-700 text-white"
                  >
                    {FURNITURE_CATALOG.map((c) => (
                      <option key={c.kind} value={c.kind}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                  <button
                    onClick={handleAddFurniture}
                    className="px-2.5 py-1.5 rounded bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold inline-flex items-center gap-1"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    Add
                  </button>
                </div>
              </div>

              {/* Selected Furniture Editor */}
              {selectedFurn && (
                <div className="p-3 rounded-xl bg-cyan-950/30 border border-cyan-500/50 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-white capitalize">
                      {selectedFurn.kind.replace(/_/g, " ")}
                    </span>
                    <div className="flex items-center gap-1">
                      <button
                        onClick={() =>
                          setFurniture(customization.furniture.map((f) =>
                              f.id === selectedFurn.id
                                ? { ...f, rotation_y: f.rotation_y + Math.PI / 4 }
                                : f
                            ))
                        }
                        title="Rotate 45°"
                        className="p-1 rounded bg-slate-800 text-cyan-300 hover:text-white"
                      >
                        <RotateCw className="w-3.5 h-3.5" />
                      </button>
                      <button
                        onClick={() => {
                          setFurniture(customization.furniture.filter(
                              (f) => f.id !== selectedFurn.id
                            ));
                          updateView3D({ selectedFurnitureId: null });
                        }}
                        title="Remove"
                        className="p-1 rounded bg-slate-800 text-rose-400 hover:text-rose-300"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <label>
                      <span className="text-[10px] text-slate-400">Pos X (m)</span>
                      <input
                        type="number"
                        step="0.1"
                        value={selectedFurn.position[0]}
                        onChange={(e) =>
                          setFurniture(customization.furniture.map((f) =>
                              f.id === selectedFurn.id
                                ? {
                                    ...f,
                                    position: [
                                      Number(e.target.value),
                                      f.position[1],
                                      f.position[2],
                                    ],
                                  }
                                : f
                            ))
                        }
                        className="w-full px-2 py-1 rounded bg-slate-950 border border-slate-700 text-white font-mono"
                      />
                    </label>
                    <label>
                      <span className="text-[10px] text-slate-400">Pos Z (m)</span>
                      <input
                        type="number"
                        step="0.1"
                        value={selectedFurn.position[2]}
                        onChange={(e) =>
                          setFurniture(customization.furniture.map((f) =>
                              f.id === selectedFurn.id
                                ? {
                                    ...f,
                                    position: [
                                      f.position[0],
                                      f.position[1],
                                      Number(e.target.value),
                                    ],
                                  }
                                : f
                            ))
                        }
                        className="w-full px-2 py-1 rounded bg-slate-950 border border-slate-700 text-white font-mono"
                      />
                    </label>
                  </div>
                </div>
              )}

              {/* Furniture list */}
              <div className="space-y-1.5">
                {customization.furniture.map((f) => (
                  <button
                    key={f.id}
                    onClick={() => updateView3D({ selectedFurnitureId: f.id })}
                    className={`w-full text-left px-3 py-2 rounded-lg border flex items-center justify-between ${
                      view3d.selectedFurnitureId === f.id
                        ? "bg-cyan-950/40 border-cyan-500 text-white"
                        : "bg-[#131822] border-slate-800 text-slate-300 hover:border-slate-700"
                    }`}
                  >
                    <span className="capitalize">{f.kind.replace(/_/g, " ")}</span>
                    <span className="text-[10px] font-mono text-slate-400">
                      {iar?.rooms.find((r) => r.id === f.room_id)?.name || f.room_id}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {rightTab === "rooms" && (
            <div className="space-y-2">
              <p className="text-[10px] text-slate-500">Select a room to give it its own floor, wall and ceiling finish.</p>
              {view3d.isolatedRoomId && (
                <button
                  onClick={() => updateView3D({ isolatedRoomId: null })}
                  className="w-full py-1.5 rounded-lg bg-cyan-500/20 border border-cyan-500/50 text-cyan-300 font-medium"
                >
                  Exit Room Isolation
                </button>
              )}
              {builtRooms.map((r) => (
                <div
                  key={r.id}
                  onClick={() => updateView3D({ selectedRoomId: r.id })}
                  className={`cursor-pointer p-3 rounded-xl border transition ${
                    view3d.selectedRoomId === r.id
                      ? "bg-cyan-950/40 border-cyan-500"
                      : "bg-[#131822] border-slate-800 hover:border-slate-700"
                  }`}
                >
                  <div className="font-semibold text-white flex justify-between">
                    <span>{r.name}</span>
                    <span className="font-mono text-cyan-300">{formatArea(r.area_sqm, units)}</span>
                  </div>
                  <div className="text-[11px] text-slate-400 mt-1 flex justify-between items-center">
                    <span className="capitalize">
                      {r.room_type.replace("_", " ")}
                      {(iar?.config.num_floors ?? 1) > 1 && ` · floor ${r.floor + 1}`}
                    </span>
                    <button
                      onClick={(ev) => {
                        ev.stopPropagation();
                        updateView3D({
                          selectedRoomId: r.id,
                          isolatedRoomId:
                            view3d.isolatedRoomId === r.id ? null : r.id,
                        });
                      }}
                      className="text-cyan-400 hover:underline"
                    >
                      {view3d.isolatedRoomId === r.id ? "Unisolate" : "Isolate"}
                    </button>
                  </div>
                  {view3d.selectedRoomId === r.id && (
                    <RoomFinishEditor roomId={r.id} customization={customization} onChange={updateCustom} />
                  )}
                </div>
              ))}
            </div>
          )}

          {rightTab === "quantities" && (
            <QuantitiesPanel projectId={project.id} customization={customization} onChange={updateCustom} />
          )}

          {rightTab === "checks" && (
            <ChecksPanel
              projectId={project.id}
              units={iar?.config.units ?? "meters"}
              customization={customization}
              onChange={updateCustom}
              onShowRoom={(id) => updateView3D({ selectedRoomId: id, showRoof: false, firstPerson: false })}
            />
          )}

          {rightTab === "present" && (
            <PresentPanel
              projectId={project.id}
              projectName={project.name}
              scene={scene}
              customization={customization}
              view3d={view3d}
              updateView3D={updateView3D}
              studio={studio}
              playback={playback}
              setPlayback={setPlayback}
            />
          )}

          {rightTab === "export" && (
            <ExportPanel
              exporting={exporting}
              error={panelError}
              customization={customization}
              onChange={updateCustom}
              onExport={(fmt, paper) => void handleExport(fmt, paper)}
            />
          )}
        </div>

        <div className="p-4 border-t border-slate-800 bg-[#0b0e14]">
          <button
            onClick={handleSaveCustomization}
            disabled={saving || !customizationDirty}
            className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg text-xs font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950 transition disabled:opacity-50"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            {saving ? "Saving…" : customizationDirty ? "Save style & furniture" : "All changes saved"}
          </button>
        </div>
      </aside>

      {showDiagnostics && (
        <DiagnosticsModal
          projectId={project.id}
          onClose={() => setShowDiagnostics(false)}
        />
      )}
    </div>
  );
}
