"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowDown,
  ArrowLeft,
  AlertTriangle,
  ArrowRight,
  ArrowUp,
  Copy,
  DoorOpen,
  Eye,
  Hand,
  History,
  Loader2,
  Magnet,
  Maximize2,
  MoveHorizontal,
  MousePointer2,
  PenTool,
  Redo2,
  RefreshCw,
  Ruler,
  Save,
  Square,
  TrendingUp,
  Columns3,
  Trash2,
  Undo2,
  UploadCloud,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import DiagnosticsModal from "@/components/DiagnosticsModal";
import VersionHistoryModal from "@/components/VersionHistoryModal";
import { api } from "@/lib/api";
import { copyGroundFloor, floorLabel, floorPlan, hasOwnLayout, localizeFloor, mergeFloor, moveFloor, sheetOf, storeyWallHeight } from "@/lib/floors";
import { MIN_STAIR_SIZE, flightWidth, stairBounds, stairSymbol } from "@/lib/stairShapes";
import { formatArea, formatLength, fromDisplay, inputStep, toDisplay, unitSuffix } from "@/lib/units";
import { useProjectStore } from "@/stores/useProjectStore";
import type {
  DoorElement,
  IARModel,
  RoomType,
  ColumnElement,
  StaircaseElement,
  Units,
  ValueSource,
  WallSegment,
  WindowElement,
} from "@/types/architecture";

type EditorTool = "select" | "pan" | "draw_wall" | "add_door" | "add_window" | "add_stairs" | "add_column" | "measure" | "calibrate";
type Selection =
  | { kind: "wall"; id: string }
  | { kind: "room"; id: string }
  | { kind: "door"; id: string }
  | { kind: "window"; id: string }
  | { kind: "stairs"; id: string }
  | { kind: "column"; id: string }
  | null;

const ROOM_COLORS: Record<string, string> = {
  living_room: "rgba(56, 189, 248, 0.16)",
  bedroom: "rgba(168, 85, 247, 0.16)",
  kitchen: "rgba(251, 146, 60, 0.16)",
  bathroom: "rgba(45, 212, 191, 0.18)",
  dining: "rgba(250, 204, 21, 0.15)",
  office: "rgba(99, 102, 241, 0.16)",
  hallway: "rgba(148, 163, 184, 0.14)",
  balcony: "rgba(132, 204, 22, 0.14)",
  garage: "rgba(120, 113, 108, 0.16)",
  other: "rgba(148, 163, 184, 0.12)",
};

const TOOLS: { id: EditorTool; icon: typeof MousePointer2; label: string; key: string }[] = [
  { id: "select", icon: MousePointer2, label: "Select (V): click an element, drag wall endpoints", key: "v" },
  { id: "pan", icon: Hand, label: "Pan (H): drag to move the view. Middle mouse also pans", key: "h" },
  { id: "draw_wall", icon: PenTool, label: "Draw wall (W): click start, click end. Shift locks to 0/90°", key: "w" },
  { id: "add_door", icon: DoorOpen, label: "Add door (D): click on a wall", key: "d" },
  { id: "add_window", icon: Square, label: "Add window (N): click on a wall", key: "n" },
  { id: "add_stairs", icon: TrendingUp, label: "Add stairs (S): click two opposite corners", key: "s" },
  { id: "add_column", icon: Columns3, label: "Add column (O): click where it stands", key: "o" },
  { id: "measure", icon: MoveHorizontal, label: "Measure (M): click two points. Shift locks to 0/90°", key: "m" },
  { id: "calibrate", icon: Ruler, label: "Scale calibration (C): click two points of a known distance", key: "c" },
];

const MIN_ZOOM = 0.25;
const MAX_ZOOM = 12;
const HISTORY_LIMIT = 60;

function distPointToSeg(px: number, py: number, x1: number, y1: number, x2: number, y2: number) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const lenSq = dx * dx + dy * dy;
  if (lenSq < 1e-10) return { dist: Math.hypot(px - x1, py - y1), ratio: 0.5 };
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq));
  return { dist: Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy)), ratio: t };
}

function pointInPoly(pt: [number, number], poly: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i];
    const [xj, yj] = poly[j];
    if (yi > pt[1] !== yj > pt[1] && pt[0] < ((xj - xi) * (pt[1] - yi)) / (yj - yi + 1e-12) + xi) {
      inside = !inside;
    }
  }
  return inside;
}

/** Area-weighted polygon centroid (falls back to vertex mean for degenerate shapes). */
function polygonCentroid(poly: [number, number][]): [number, number] {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const f = poly[j][0] * poly[i][1] - poly[i][0] * poly[j][1];
    a += f;
    cx += (poly[j][0] + poly[i][0]) * f;
    cy += (poly[j][1] + poly[i][1]) * f;
  }
  if (Math.abs(a) < 1e-9) {
    const n = poly.length || 1;
    return [poly.reduce((s, p) => s + p[0], 0) / n, poly.reduce((s, p) => s + p[1], 0) / n];
  }
  return [cx / (3 * a), cy / (3 * a)];
}

/** Plan symbol of a door in its own frame: x along the wall, y towards the side it opens "out" to. */
function doorSwingPath(d: DoorElement, half: number, t: number): string {
  if (d.style === "opening") return "";
  if (d.style === "garage") return `M ${-half} 0 L ${half} 0`;
  if (d.swing_direction === "sliding") return `M ${-half} ${-t * 0.2} L ${half * 0.1} ${-t * 0.2} M ${-half * 0.1} ${t * 0.2} L ${half} ${t * 0.2}`;
  if (d.swing_direction === "double")
    return [-1, 1].map((s) => `M ${s * half} 0 L ${s * half} ${-half} A ${half} ${half} 0 0 ${s < 0 ? 1 : 0} 0 0`).join(" ");
  const hinge = d.swing_direction.startsWith("right") ? 1 : -1;
  const side = d.swing_direction.endsWith("out") ? 1 : -1;
  const r = half * 2;
  return `M ${hinge * half} 0 L ${hinge * half} ${side * r} A ${r} ${r} 0 0 ${hinge * side > 0 ? 1 : 0} ${-hinge * half} 0`;
}

const wallLength = (w: WallSegment) => Math.hypot(w.end[0] - w.start[0], w.end[1] - w.start[1]);
const round3 = (v: number) => Math.round(v * 1000) / 1000;
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

function SourceBadge({ source, confidence, flagged }: { source: ValueSource; confidence?: number; flagged?: boolean }) {
  const cls =
    source === "user"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-700/50"
      : source === "detected"
      ? "bg-cyan-500/15 text-cyan-300 border-cyan-700/50"
      : "bg-amber-500/15 text-amber-300 border-amber-700/50";
  const label = source === "user" ? "Edited by you" : source === "detected" ? "Detected" : "Estimated";
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className={`text-[10px] px-1.5 py-0.5 rounded border font-medium ${cls}`}>{label}</span>
      {source !== "user" && confidence !== undefined && (
        <span className="text-[10px] text-slate-500">confidence {Math.round(confidence * 100)}%</span>
      )}
      {flagged && (
        <span className="text-[10px] px-1.5 py-0.5 rounded border border-amber-700/50 bg-amber-500/15 text-amber-300">
          Verify
        </span>
      )}
    </div>
  );
}

/** Length input that shows the project units, stores metres and commits on blur / Enter. */
function LengthField({
  label,
  meters,
  units,
  min,
  max,
  onCommit,
}: {
  label: string;
  meters: number;
  units: Units;
  min: number;
  max: number;
  onCommit: (meters: number) => void;
}) {
  const [text, setText] = useState(String(toDisplay(meters, units)));
  useEffect(() => setText(String(toDisplay(meters, units))), [meters, units]);
  const commit = () => {
    const v = Number(text);
    if (!Number.isFinite(v) || text.trim() === "") {
      setText(String(toDisplay(meters, units)));
      return;
    }
    const m = round3(clamp(fromDisplay(v, units), min, max));
    setText(String(toDisplay(m, units)));
    if (Math.abs(m - meters) > 1e-6) onCommit(m);
  };
  return (
    <div>
      <label className="block text-[11px] text-slate-400 mb-1">
        {label} ({unitSuffix(units)})
      </label>
      <input
        type="number"
        step={inputStep(units)}
        min={toDisplay(min, units)}
        max={toDisplay(max, units)}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
        }}
        className="w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white font-mono outline-none focus:border-cyan-500"
      />
      <p className="text-[10px] text-slate-500 mt-0.5">
        {formatLength(min, units)} – {formatLength(max, units)}
      </p>
    </div>
  );
}

export default function FloorPlanEditorStage() {
  const { project, iar: building, savedIar, setIAR, saveIARAndConfig, restoreVersion, setStage, loading } = useProjectStore();
  const [chosenFloor, setChosenFloor] = useState(0);
  const floorCount = building?.config.num_floors ?? 1;
  const floor = Math.min(chosenFloor, floorCount - 1);
  // `iar` is the chosen floor alone, in the frame of its own drawing. `building` is everything.
  const iar = useMemo(() => (building ? localizeFloor(building, floor) : null), [building, floor]);
  const [showBelow, setShowBelow] = useState(true);
  const [nudge, setNudge] = useState(0.05);
  const [stairStart, setStairStart] = useState<[number, number] | null>(null);

  const svgRef = useRef<SVGSVGElement>(null);
  const [tool, setTool] = useState<EditorTool>("select");
  const [selection, setSelection] = useState<Selection>(null);
  const [bgOpacity, setBgOpacity] = useState(0.45);
  const [showRooms, setShowRooms] = useState(true);
  const [showOpenings, setShowOpenings] = useState(true);
  const [showDimensions, setShowDimensions] = useState(false);

  // View transform, in SVG viewBox (image pixel) units: screen = (img * zoom + pan) * fit
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const viewRef = useRef({ zoom: 1, pan: { x: 0, y: 0 } });
  viewRef.current = { zoom, pan };
  const panStart = useRef({ x: 0, y: 0, panX: 0, panY: 0, scale: 1 });

  const [dragHandle, setDragHandle] = useState<{ wallId: string; endpoint: "start" | "end" } | null>(null);
  const [drawStartPx, setDrawStartPx] = useState<[number, number] | null>(null);
  const [mousePx, setMousePx] = useState<[number, number] | null>(null);
  const [calPointsPx, setCalPointsPx] = useState<[number, number][]>([]);
  // Measuring tape, in plan metres
  const [measure, setMeasure] = useState<[number, number][]>([]);
  const [calDistInput, setCalDistInput] = useState("5");
  const [calUnits, setCalUnits] = useState<Units>("meters");
  // The wall list the current rooms were computed from. Unsaved / stale state is derived by
  // identity, so undoing back to the saved plan clears both flags.
  const [roomsWalls, setRoomsWalls] = useState<WallSegment[] | null>(null);
  const [busy, setBusy] = useState<null | "rooms" | "save" | "align">(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showDiagnostics, setShowDiagnostics] = useState(false);
  const history = useRef<IARModel[]>([]);
  const [historySize, setHistorySize] = useState(0);
  const future = useRef<IARModel[]>([]);
  const [futureSize, setFutureSize] = useState(0);
  const [showVersions, setShowVersions] = useState(false);
  const lastCoalesce = useRef<{ key: string; t: number } | null>(null);

  const clearHistory = useCallback(() => {
    history.current = [];
    future.current = [];
    setHistorySize(0);
    setFutureSize(0);
  }, []);

  useEffect(() => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
    setSelection(null);
    setMeasure([]);
    clearHistory();
    setChosenFloor(0);
    setRoomsWalls(useProjectStore.getState().savedIar?.walls ?? null);
  }, [project?.id, clearHistory]);

  useEffect(() => {
    // Plan arrived after mount (e.g. analysis finished while this view was open)
    if (savedIar && !roomsWalls) setRoomsWalls(savedIar.walls);
  }, [savedIar, roomsWalls]);

  const dirty = !!building && !!savedIar && building !== savedIar;
  const wallsEdited = !!building && !!roomsWalls && building.walls !== roomsWalls;

  const markSaved = () => setRoomsWalls(useProjectStore.getState().savedIar?.walls ?? null);

  const cancelDrawing = useCallback(() => {
    setDrawStartPx(null);
    setStairStart(null);
    setCalPointsPx([]);
    setMeasure([]);
  }, []);

  const showFloor = (next: number) => {
    if (next === floor) return;
    setChosenFloor(next);
    setSelection(null);
    cancelDrawing();
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  useEffect(() => {
    if (iar?.config.units) setCalUnits(iar.config.units);
  }, [iar?.config.units]);

  /** Apply an edit, recording the previous state for undo. Edits sharing a coalesce key within 1.5 s merge. */
  const commitBuilding = useCallback(
    (next: IARModel, opts?: { coalesce?: string; geometry?: boolean }) => {
      const cur = useProjectStore.getState().iar;
      if (!cur) return;
      const now = Date.now();
      const lc = lastCoalesce.current;
      const merge = opts?.coalesce && lc && lc.key === opts.coalesce && now - lc.t < 1500;
      if (!merge) {
        history.current.push(cur);
        if (history.current.length > HISTORY_LIMIT) history.current.shift();
        setHistorySize(history.current.length);
      }
      future.current = [];
      setFutureSize(0);
      lastCoalesce.current = opts?.coalesce ? { key: opts.coalesce, t: now } : null;
      setIAR(next);
    },
    [setIAR]
  );

  /** Apply an edit of the floor on screen. */
  const commit = (next: IARModel, opts?: { coalesce?: string; geometry?: boolean }) => {
    const cur = useProjectStore.getState().iar;
    if (cur) commitBuilding(mergeFloor(cur, next, floor), opts);
  };

  const undo = useCallback(() => {
    const cur = useProjectStore.getState().iar;
    const prev = history.current.pop();
    if (!prev || !cur) return;
    future.current.push(cur);
    setHistorySize(history.current.length);
    setFutureSize(future.current.length);
    lastCoalesce.current = null;
    setIAR(prev);
    setSelection(null);
  }, [setIAR]);

  const redo = useCallback(() => {
    const cur = useProjectStore.getState().iar;
    const next = future.current.pop();
    if (!next || !cur) return;
    history.current.push(cur);
    setHistorySize(history.current.length);
    setFutureSize(future.current.length);
    lastCoalesce.current = null;
    setIAR(next);
    setSelection(null);
  }, [setIAR]);

  const deleteSelection = useCallback(() => {
    const cur = useProjectStore.getState().iar;
    if (!cur || !selection) return;
    if (selection.kind === "wall") {
      commitBuilding(
        {
          ...cur,
          walls: cur.walls.filter((w) => w.id !== selection.id),
          doors: cur.doors.filter((d) => d.wall_id !== selection.id),
          windows: cur.windows.filter((w) => w.wall_id !== selection.id),
        },
        { geometry: true }
      );
    } else if (selection.kind === "door") {
      commitBuilding({ ...cur, doors: cur.doors.filter((d) => d.id !== selection.id) });
    } else if (selection.kind === "window") {
      commitBuilding({ ...cur, windows: cur.windows.filter((w) => w.id !== selection.id) });
    } else if (selection.kind === "room") {
      commitBuilding({ ...cur, rooms: cur.rooms.filter((r) => r.id !== selection.id) });
    } else if (selection.kind === "column") {
      commitBuilding({ ...cur, columns: cur.columns.filter((c) => c.id !== selection.id) });
    } else {
      commitBuilding({ ...cur, staircases: cur.staircases.filter((s) => s.id !== selection.id) });
    }
    setSelection(null);
  }, [commitBuilding, selection]);

  // Keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
        e.preventDefault();
        redo();
        return;
      }
      if (e.key === "Delete" || e.key === "Backspace") {
        if (selection) {
          e.preventDefault();
          deleteSelection();
        }
        return;
      }
      if (e.key === "Escape") {
        cancelDrawing();
        setSelection(null);
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const match = TOOLS.find((x) => x.key === e.key.toLowerCase());
      if (match) {
        setTool(match.id);
        cancelDrawing();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undo, redo, deleteSelection, selection, cancelDrawing]);

  // Warn before leaving with unsaved edits
  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  /** Client point -> SVG viewBox (image px) coordinates, before the pan/zoom group. */
  const clientToViewBox = useCallback((clientX: number, clientY: number): [number, number] => {
    const svg = svgRef.current;
    const ctm = svg?.getScreenCTM();
    if (!svg || !ctm) return [0, 0];
    const p = new DOMPoint(clientX, clientY).matrixTransform(ctm.inverse());
    return [p.x, p.y];
  }, []);

  // Wheel zoom around the cursor. Native listener so preventDefault works (React wheel is passive).
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const [vx, vy] = clientToViewBox(e.clientX, e.clientY);
      // Normalise line/page deltas and cap per-event change so trackpads and wheels feel alike
      const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
      const factor = Math.exp(-clamp(dy, -120, 120) * 0.0015);
      const { zoom: z, pan: p } = viewRef.current;
      const nz = clamp(z * factor, MIN_ZOOM, MAX_ZOOM);
      const k = nz / z;
      const next = { zoom: nz, pan: { x: vx - (vx - p.x) * k, y: vy - (vy - p.y) * k } };
      viewRef.current = next;
      setZoom(next.zoom);
      setPan(next.pan);
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => svg.removeEventListener("wheel", onWheel);
  }, [clientToViewBox, iar !== null]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!project || !iar || !building) {
    return (
      <div className="p-10 text-center text-slate-400 text-sm">
        No analysed floor plan yet. Upload a floor plan and run analysis first.
      </div>
    );
  }

  const units = iar.config.units;
  const ppm = iar.scale.pixels_per_meter;
  const imgW = iar.image_size[0] || 1200;
  const imgH = iar.image_size[1] || 900;
  const plan = floorPlan(building, floor);
  const ownLayout = hasOwnLayout(building, floor);
  // Copies of the ground floor are drawn over the ground floor's drawing
  const sheetFloor = plan ? floor : 0;
  const previewSrc = api.previewUrl(project.floors.find((f) => f.floor === sheetFloor)?.preview_url ?? null);
  const [offsetX, offsetY] = sheetOf(building, floor).offset;
  // Walls of the floor below (or of the repeated ground floor), seen from this drawing's frame
  const belowFloor = ownLayout && floor > 0 && hasOwnLayout(building, floor - 1) ? floor - 1 : 0;
  const wallsBelow = floor > 0 && (showBelow || !ownLayout) ? building.walls.filter((w) => w.floor === belowFloor) : [];
  // Keep strokes/labels a constant on-screen size regardless of zoom
  const ui = Math.max(imgW, imgH) / 900 / zoom;

  const clientToImagePx = (clientX: number, clientY: number): [number, number] => {
    const [vx, vy] = clientToViewBox(clientX, clientY);
    return [(vx - pan.x) / zoom, (vy - pan.y) / zoom];
  };

  const zoomAtCenter = (factor: number) => {
    const vx = imgW / 2;
    const vy = imgH / 2;
    const nz = clamp(zoom * factor, MIN_ZOOM, MAX_ZOOM);
    const k = nz / zoom;
    setPan((p) => ({ x: vx - (vx - p.x) * k, y: vy - (vy - p.y) * k }));
    setZoom(nz);
  };

  const nearestWall = (mx: number, my: number, maxDist: number) => {
    let best: WallSegment | null = null;
    let bestDist = maxDist;
    let bestRatio = 0.5;
    for (const w of iar.walls) {
      const { dist, ratio } = distPointToSeg(mx, my, w.start[0], w.start[1], w.end[0], w.end[1]);
      if (dist < bestDist) {
        bestDist = dist;
        best = w;
        bestRatio = ratio;
      }
    }
    return best ? { wall: best, ratio: bestRatio } : null;
  };

  /** Hit tolerance in metres equivalent to ~10 screen pixels. */
  const hitTol = () => {
    const ctm = svgRef.current?.getScreenCTM();
    const screenPerImgPx = (ctm?.a ?? 1) * zoom;
    return Math.max(0.15, 10 / screenPerImgPx / ppm);
  };

  const snapToEndpoint = (mx: number, my: number, excludeWallId?: string): [number, number] => {
    const tol = hitTol();
    let best: [number, number] = [mx, my];
    let bestD = tol;
    for (const w of iar.walls) {
      if (w.id === excludeWallId) continue;
      for (const p of [w.start, w.end]) {
        const d = Math.hypot(p[0] - mx, p[1] - my);
        if (d < bestD) {
          bestD = d;
          best = [p[0], p[1]];
        }
      }
    }
    return best;
  };

  const lockAxis = (from: [number, number], to: [number, number], lock: boolean): [number, number] =>
    !lock ? to : Math.abs(to[0] - from[0]) >= Math.abs(to[1] - from[1]) ? [to[0], from[1]] : [from[0], to[1]];

  const handlePointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    if (e.button === 1 || tool === "pan") {
      e.preventDefault();
      const ctm = svgRef.current?.getScreenCTM();
      setIsPanning(true);
      panStart.current = { x: e.clientX, y: e.clientY, panX: pan.x, panY: pan.y, scale: ctm?.a ?? 1 };
      (e.currentTarget as Element).setPointerCapture(e.pointerId);
      return;
    }
    if (e.button !== 0) return;

    if (!ownLayout) return; // nothing of its own to edit yet

    const [px, py] = clientToImagePx(e.clientX, e.clientY);
    const mx = px / ppm;
    const my = py / ppm;

    if (tool === "calibrate") {
      setCalPointsPx((prev) => (prev.length >= 2 ? [[px, py]] : [...prev, [px, py]]));
      return;
    }

    if (tool === "measure") {
      const p = snapToEndpoint(mx, my);
      setMeasure((prev) => (prev.length === 1 ? [prev[0], lockAxis(prev[0], p, e.shiftKey)] : [p]));
      return;
    }

    if (tool === "draw_wall") {
      if (!drawStartPx) {
        const [sx, sy] = snapToEndpoint(mx, my);
        setDrawStartPx([sx * ppm, sy * ppm]);
        return;
      }
      const sx = drawStartPx[0] / ppm;
      const sy = drawStartPx[1] / ppm;
      let [ex, ey] = snapToEndpoint(mx, my);
      if (e.shiftKey) {
        if (Math.abs(ex - sx) >= Math.abs(ey - sy)) ey = sy;
        else ex = sx;
      }
      if (Math.hypot(ex - sx, ey - sy) >= 0.2) {
        const newWall: WallSegment = {
          id: `wall_user_${Date.now().toString(36)}`,
          start: [round3(sx), round3(sy)],
          end: [round3(ex), round3(ey)],
          thickness: iar.config.wall_thickness,
          height: storeyWallHeight(iar.config, floor),
          floor,
          is_exterior: false,
          kind: "wall",
          confidence: 1,
          source: "user",
          flagged: false,
        };
        commit({ ...iar, walls: [...iar.walls, newWall] }, { geometry: true });
        setSelection({ kind: "wall", id: newWall.id });
      }
      // Chain: the end of this wall starts the next one
      setDrawStartPx([ex * ppm, ey * ppm]);
      return;
    }

    if (tool === "add_door" || tool === "add_window") {
      const hit = nearestWall(mx, my, Math.max(0.6, hitTol()));
      if (!hit) {
        setNotice("Click on (or close to) a wall to place the opening.");
        return;
      }
      const L = wallLength(hit.wall);
      const width = tool === "add_door" ? 0.9 : 1.2;
      if (L < width + 0.1) {
        setNotice(`That wall is only ${formatLength(L, units)} long, too short for this opening.`);
        return;
      }
      const half = (width / 2 + 0.05) / L;
      const ratio = round3(clamp(hit.ratio, Math.max(0.02, half), Math.min(0.98, 1 - half)));
      if (tool === "add_door") {
        const door: DoorElement = {
          id: `door_user_${Date.now().toString(36)}`,
          wall_id: hit.wall.id,
          position_ratio: ratio,
          width,
          height: iar.config.door_height,
          swing_direction: "left_in",
          style: "standard",
          floor: hit.wall.floor,
          confidence: 1,
          source: "user",
          flagged: false,
        };
        commit({ ...iar, doors: [...iar.doors, door] });
        setSelection({ kind: "door", id: door.id });
      } else {
        const win: WindowElement = {
          id: `win_user_${Date.now().toString(36)}`,
          wall_id: hit.wall.id,
          position_ratio: ratio,
          width,
          height: iar.config.window_height,
          sill_height: iar.config.window_sill_height,
          style: "casement",
          floor: hit.wall.floor,
          confidence: 1,
          source: "user",
          flagged: false,
        };
        commit({ ...iar, windows: [...iar.windows, win] });
        setSelection({ kind: "window", id: win.id });
      }
      return;
    }

    if (tool === "add_stairs") {
      if (!stairStart) {
        setStairStart([mx, my]);
        return;
      }
      const [x0, x1] = [Math.min(stairStart[0], mx), Math.max(stairStart[0], mx)].map(round3);
      const [y0, y1] = [Math.min(stairStart[1], my), Math.max(stairStart[1], my)].map(round3);
      setStairStart(null);
      if (Math.min(x1 - x0, y1 - y0) < 0.5 || Math.max(x1 - x0, y1 - y0) < 1) {
        setNotice(`Stairs need at least ${formatLength(0.5, units)} × ${formatLength(1, units)}. Click two opposite corners.`);
        return;
      }
      const stairs: StaircaseElement = {
        id: `stairs_user_${Date.now().toString(36)}`,
        polygon: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
        floor,
        direction: x1 - x0 >= y1 - y0 ? "east" : "north",
        // Comfortable risers are about 18 cm high
        steps: clamp(Math.round((storeyWallHeight(iar.config, floor) + iar.config.floor_thickness) / 0.18), 2, 40),
        shape: "straight",
        turn: "right",
        confidence: 1,
        source: "user",
      };
      commit({ ...iar, staircases: [...iar.staircases, stairs] });
      setSelection({ kind: "stairs", id: stairs.id });
      setTool("select");
      return;
    }

    if (tool === "add_column") {
      const column: ColumnElement = {
        id: `column_user_${Date.now().toString(36)}`,
        position: [round3(mx), round3(my)],
        size: 0.3,
        shape: "square",
        floor,
        source: "user",
      };
      commit({ ...iar, columns: [...iar.columns, column] });
      setSelection({ kind: "column", id: column.id });
      return;
    }

    // Select tool: columns first, then walls, stairs and rooms
    const columnHit = iar.columns.find((c) => Math.hypot(c.position[0] - mx, c.position[1] - my) <= Math.max(c.size * 0.6, hitTol()));
    if (columnHit) {
      setSelection({ kind: "column", id: columnHit.id });
      return;
    }
    const hit = nearestWall(mx, my, hitTol());
    if (hit) {
      setSelection({ kind: "wall", id: hit.wall.id });
      return;
    }
    const stairHit = iar.staircases.find((s) => s.polygon.length >= 3 && pointInPoly([mx, my], s.polygon));
    if (stairHit) {
      setSelection({ kind: "stairs", id: stairHit.id });
      return;
    }
    for (const r of iar.rooms) {
      if (r.polygon.length >= 3 && pointInPoly([mx, my], r.polygon)) {
        setSelection({ kind: "room", id: r.id });
        return;
      }
    }
    setSelection(null);
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (isPanning) {
      const s = panStart.current.scale || 1;
      setPan({
        x: panStart.current.panX + (e.clientX - panStart.current.x) / s,
        y: panStart.current.panY + (e.clientY - panStart.current.y) / s,
      });
      return;
    }
    const [px, py] = clientToImagePx(e.clientX, e.clientY);
    setMousePx([px, py]);

    if (dragHandle) {
      let [mx, my] = snapToEndpoint(px / ppm, py / ppm, dragHandle.wallId);
      const wall = iar.walls.find((w) => w.id === dragHandle.wallId);
      if (wall && e.shiftKey) {
        const other = dragHandle.endpoint === "start" ? wall.end : wall.start;
        if (Math.abs(mx - other[0]) >= Math.abs(my - other[1])) my = other[1];
        else mx = other[0];
      }
      commit(
        {
          ...iar,
          walls: iar.walls.map((w) =>
            w.id === dragHandle.wallId ? { ...w, [dragHandle.endpoint]: [round3(mx), round3(my)], source: "user" } : w
          ),
        },
        { coalesce: `drag-${dragHandle.wallId}-${dragHandle.endpoint}`, geometry: true }
      );
    }
  };

  const handlePointerUp = (e: React.PointerEvent<SVGSVGElement>) => {
    if (isPanning) (e.currentTarget as Element).releasePointerCapture?.(e.pointerId);
    setIsPanning(false);
    if (dragHandle) lastCoalesce.current = null;
    setDragHandle(null);
  };

  const calDistanceMeters = () => fromDisplay(parseFloat(calDistInput), calUnits);

  const applyScaleCalibration = async () => {
    if (calPointsPx.length !== 2) return;
    const dist = calDistanceMeters();
    if (!Number.isFinite(dist) || dist <= 0) {
      setNotice("Enter the real distance between the two points.");
      return;
    }
    const ok = await saveIARAndConfig(project.id, {
      iar: building,
      scale_calibration: {
        point1_px: calPointsPx[0],
        point2_px: calPointsPx[1],
        distance_meters: dist,
        floor: sheetFloor,
      },
    });
    if (ok) {
      setCalPointsPx([]);
      setTool("select");
      markSaved();
      clearHistory();
      setNotice(
        `Scale applied to ${floorCount > 1 ? "this drawing" : "all plan dimensions"}. Furniture was cleared and is placed again with the 3D model.`
      );
    }
  };

  const rebuildRooms = async (): Promise<IARModel | null> => {
    setBusy("rooms");
    try {
      const res = await api.recomputeRooms(project.id, useProjectStore.getState().iar ?? building);
      commitBuilding(res.iar);
      setRoomsWalls(res.iar.walls);
      setSelection(null);
      return res.iar;
    } catch (err) {
      setNotice(err instanceof Error ? `Could not rebuild rooms: ${err.message}` : "Could not rebuild rooms");
      return null;
    } finally {
      setBusy(null);
    }
  };

  const save = async (): Promise<boolean> => {
    setBusy("save");
    try {
      let current = useProjectStore.getState().iar ?? building;
      if (wallsEdited) {
        const rebuilt = await rebuildRooms();
        if (rebuilt) current = rebuilt;
      }
      const ok = await saveIARAndConfig(project.id, { iar: current });
      if (ok) markSaved();
      return ok;
    } finally {
      setBusy(null);
    }
  };

  /** Moving a whole floor keeps its rooms valid, so they need no rebuild. */
  const commitMove = (next: IARModel, coalesce?: string) => {
    commitBuilding(next, { coalesce });
    if (!wallsEdited) setRoomsWalls(next.walls);
  };

  const nudgeFloor = (dx: number, dy: number) =>
    commitMove(moveFloor(building, floor, dx * nudge, dy * nudge), `move-floor-${floor}`);

  const alignFloor = async () => {
    setBusy("align");
    try {
      const res = await api.alignFloor(project.id, building, floor);
      commitMove(res.iar);
      setNotice(
        res.matched >= 0.3
          ? `Lined up: ${Math.round(res.matched * 100)}% of this floor's walls stand on walls below.`
          : "Few walls match the floor below. Check the position yourself."
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not line up this floor");
    } finally {
      setBusy(null);
    }
  };

  const editCopy = () => {
    const next = copyGroundFloor(building, floor);
    commitBuilding(next);
    if (!wallsEdited) setRoomsWalls(next.walls);
    setNotice(`Floor ${floor + 1} is now a copy you can change. The ground floor stays as it is.`);
  };

  const handleRestore = async (versionId: string) => {
    if (dirty && !window.confirm("You have unsaved edits. Restoring an earlier version discards them. Continue?")) return;
    if (await restoreVersion(project.id, versionId)) {
      markSaved();
      clearHistory();
      setSelection(null);
      setShowVersions(false);
      setNotice("Earlier version restored.");
    }
  };

  const handleContinue = async () => {
    if (dirty && !(await save())) return;
    setStage("configure");
  };

  const snapEndpoints = () => {
    const tol = 0.35;
    const pts: { wallIdx: number; end: "start" | "end"; x: number; y: number }[] = [];
    iar.walls.forEach((w, idx) => {
      pts.push({ wallIdx: idx, end: "start", x: w.start[0], y: w.start[1] });
      pts.push({ wallIdx: idx, end: "end", x: w.end[0], y: w.end[1] });
    });
    const nextWalls = iar.walls.map((w) => ({ ...w, start: [...w.start] as [number, number], end: [...w.end] as [number, number] }));
    const visited = new Set<number>();
    let changed = 0;
    for (let i = 0; i < pts.length; i++) {
      if (visited.has(i)) continue;
      const cluster = [i];
      visited.add(i);
      for (let j = i + 1; j < pts.length; j++) {
        if (!visited.has(j) && Math.hypot(pts[j].x - pts[i].x, pts[j].y - pts[i].y) <= tol) {
          visited.add(j);
          cluster.push(j);
        }
      }
      if (cluster.length < 2) continue;
      const mx = round3(cluster.reduce((s, k) => s + pts[k].x, 0) / cluster.length);
      const my = round3(cluster.reduce((s, k) => s + pts[k].y, 0) / cluster.length);
      for (const k of cluster) {
        const w = nextWalls[pts[k].wallIdx];
        if (w[pts[k].end][0] !== mx || w[pts[k].end][1] !== my) {
          w[pts[k].end] = [mx, my];
          w.source = "user";
          changed++;
        }
      }
    }
    if (changed) {
      commit({ ...iar, walls: nextWalls }, { geometry: true });
      setNotice(`Snapped ${changed} wall endpoint${changed === 1 ? "" : "s"}.`);
    } else {
      setNotice("All wall corners are already connected.");
    }
  };

  const selectedWall = selection?.kind === "wall" ? iar.walls.find((w) => w.id === selection.id) : undefined;
  const selectedRoom = selection?.kind === "room" ? iar.rooms.find((r) => r.id === selection.id) : undefined;
  const selectedDoor = selection?.kind === "door" ? iar.doors.find((d) => d.id === selection.id) : undefined;
  const selectedWindow = selection?.kind === "window" ? iar.windows.find((w) => w.id === selection.id) : undefined;

  const selectedStairs = selection?.kind === "stairs" ? iar.staircases.find((s) => s.id === selection.id) : undefined;
  const updateStairs = (id: string, patch: Partial<StaircaseElement>) =>
    commit(
      { ...iar, staircases: iar.staircases.map((s) => (s.id === id ? { ...s, ...patch, source: "user" } : s)) },
      { coalesce: `stairs-${id}` }
    );

  const selectedColumn = selection?.kind === "column" ? iar.columns.find((c) => c.id === selection.id) : undefined;
  const updateColumn = (id: string, patch: Partial<ColumnElement>) =>
    commit({ ...iar, columns: iar.columns.map((c) => (c.id === id ? { ...c, ...patch } : c)) }, { coalesce: `column-${id}` });

  const openingCenter = (wallId: string, ratio: number) => {
    const wall = iar.walls.find((w) => w.id === wallId);
    if (!wall) return null;
    const x = (wall.start[0] + (wall.end[0] - wall.start[0]) * ratio) * ppm;
    const y = (wall.start[1] + (wall.end[1] - wall.start[1]) * ratio) * ppm;
    const ang = (Math.atan2(wall.end[1] - wall.start[1], wall.end[0] - wall.start[0]) * 180) / Math.PI;
    return { x, y, ang, wall };
  };

  const updateDoor = (id: string, patch: Partial<DoorElement>, key: string) =>
    commit({ ...iar, doors: iar.doors.map((d) => (d.id === id ? { ...d, ...patch, source: "user" } : d)) }, { coalesce: key });
  const updateWindow = (id: string, patch: Partial<WindowElement>, key: string) =>
    commit({ ...iar, windows: iar.windows.map((w) => (w.id === id ? { ...w, ...patch, source: "user" } : w)) }, { coalesce: key });
  const updateWall = (id: string, patch: Partial<WallSegment>, key: string, geometry = false) =>
    commit({ ...iar, walls: iar.walls.map((w) => (w.id === id ? { ...w, ...patch, source: "user" } : w)) }, { coalesce: key, geometry });

  /** Sets an exact length by moving the end point; the start stays put. */
  const setWallLength = (wall: WallSegment, length: number) => {
    const k = length / Math.max(wallLength(wall), 1e-6);
    const end: [number, number] = [
      round3(wall.start[0] + (wall.end[0] - wall.start[0]) * k),
      round3(wall.start[1] + (wall.end[1] - wall.start[1]) * k),
    ];
    const joined = iar.walls.some(
      (w) => w.id !== wall.id && [w.start, w.end].some((p) => Math.hypot(p[0] - wall.end[0], p[1] - wall.end[1]) < 0.03)
    );
    updateWall(wall.id, { end }, `wall-len-${wall.id}`, true);
    if (joined) setNotice("Length set. Another wall met the end that moved, so check that corner.");
  };

  /** Allowed position range so the opening stays inside its wall. */
  const ratioRange = (wallId: string, width: number): [number, number] => {
    const wall = iar.walls.find((w) => w.id === wallId);
    const L = wall ? wallLength(wall) : 1;
    const half = Math.min(0.48, (width / 2) / Math.max(L, 1e-6));
    return [Math.max(0.02, half), Math.min(0.98, 1 - half)];
  };

  const flaggedCount =
    iar.walls.filter((w) => w.flagged).length +
    iar.doors.filter((d) => d.flagged).length +
    iar.windows.filter((w) => w.flagged).length +
    iar.rooms.filter((r) => r.flagged).length;

  // Outer extent of the wall graph (wall centrelines plus half the thickness on each side)
  const wallExtent: [number, number] | null = (() => {
    if (!iar.walls.length) return null;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const w of iar.walls) {
      const h = w.thickness / 2;
      for (const p of [w.start, w.end]) {
        x0 = Math.min(x0, p[0] - h);
        y0 = Math.min(y0, p[1] - h);
        x1 = Math.max(x1, p[0] + h);
        y1 = Math.max(y1, p[1] + h);
      }
    }
    return [x1 - x0, y1 - y0];
  })();

  const calPxLen =calPointsPx.length === 2 ? Math.hypot(calPointsPx[1][0] - calPointsPx[0][0], calPointsPx[1][1] - calPointsPx[0][1]) : 0;
  const cursorReadout = mousePx ? `${formatLength(mousePx[0] / ppm, units)}, ${formatLength(mousePx[1] / ppm, units)}` : "–";
  const drawPreviewLen =
    drawStartPx && mousePx ? Math.hypot(mousePx[0] - drawStartPx[0], mousePx[1] - drawStartPx[1]) / ppm : null;

  return (
    <div className="flex h-full min-h-0 overflow-hidden">
      {/* Tool rail */}
      <aside className="w-14 border-r border-slate-800 bg-[#0c0f15] flex flex-col items-center py-3 gap-2 shrink-0">
        {TOOLS.map((t) => {
          const Icon = t.icon;
          const active = tool === t.id;
          return (
            <button
              key={t.id}
              onClick={() => {
                setTool(t.id);
                cancelDrawing();
              }}
              title={t.label}
              aria-label={t.label}
              aria-pressed={active}
              className={`w-10 h-10 rounded-lg flex items-center justify-center transition ${
                active ? "bg-cyan-500 text-slate-950 shadow-md shadow-cyan-500/20" : "text-slate-400 hover:text-white hover:bg-slate-800"
              }`}
            >
              <Icon className="w-4 h-4" />
            </button>
          );
        })}
        <div className="w-8 border-t border-slate-800 my-1" />
        <button
          onClick={undo}
          disabled={historySize === 0}
          title="Undo (Ctrl+Z)"
          aria-label="Undo"
          className="w-10 h-10 rounded-lg flex items-center justify-center text-slate-400 hover:text-white hover:bg-slate-800 disabled:opacity-30 disabled:hover:bg-transparent"
        >
          <Undo2 className="w-4 h-4" />
        </button>
        <button
          onClick={redo}
          disabled={futureSize === 0}
          title="Redo (Ctrl+Y)"
          aria-label="Redo"
          className="w-10 h-10 rounded-lg flex items-center justify-center text-slate-400 hover:text-white hover:bg-slate-800 disabled:opacity-30 disabled:hover:bg-transparent"
        >
          <Redo2 className="w-4 h-4" />
        </button>
        <button
          onClick={() => setShowVersions(true)}
          disabled={loading}
          title="Earlier versions"
          aria-label="Earlier versions"
          className="w-10 h-10 rounded-lg flex items-center justify-center text-slate-400 hover:text-white hover:bg-slate-800 disabled:opacity-30 disabled:hover:bg-transparent"
        >
          <History className="w-4 h-4" />
        </button>
      </aside>

      {/* Canvas */}
      <div className="flex-1 min-w-0 relative bg-[#080a0e] overflow-hidden flex flex-col">
        <div className="border-b border-slate-800/80 bg-[#0b0e14] px-3 py-1.5 flex items-center gap-1.5 text-xs shrink-0 overflow-x-auto" role="tablist" aria-label="Floors">
          {Array.from({ length: floorCount }, (_, f) => (
            <button
              key={f}
              role="tab"
              aria-selected={f === floor}
              onClick={() => showFloor(f)}
              className={`px-3 py-1 rounded-md shrink-0 transition ${
                f === floor ? "bg-cyan-500 text-slate-950 font-semibold" : "text-slate-300 hover:bg-slate-800"
              }`}
            >
              {floorLabel(f)}
              {!hasOwnLayout(building, f) && <span className="opacity-70"> · repeats ground</span>}
            </button>
          ))}
          <button
            onClick={() => setStage("upload")}
            className="px-2.5 py-1 rounded-md shrink-0 text-cyan-300 hover:bg-slate-800 inline-flex items-center gap-1.5"
            title="Upload a plan for another floor"
          >
            <UploadCloud className="w-3.5 h-3.5" />
            Add or replace plans
          </button>
        </div>
        <div className="min-h-11 border-b border-slate-800/80 bg-[#0d1118] px-4 py-1.5 flex flex-wrap items-center justify-between text-xs shrink-0 gap-x-3 gap-y-1.5">
          <div className="flex items-center gap-4">
            <label className="flex items-center gap-2 text-slate-400 shrink-0">
              <Eye className="w-3.5 h-3.5" />
              Plan
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={bgOpacity}
                onChange={(e) => setBgOpacity(Number(e.target.value))}
                className="w-20 accent-cyan-500"
                aria-label="Plan image opacity"
              />
            </label>
            {[
              { label: "Rooms", value: showRooms, set: setShowRooms },
              { label: "Openings", value: showOpenings, set: setShowOpenings },
              { label: "Dimensions", value: showDimensions, set: setShowDimensions },
              ...(floor > 0 && ownLayout ? [{ label: "Floor below", value: showBelow, set: setShowBelow }] : []),
            ].map((o) => (
              <label key={o.label} className="flex items-center gap-1.5 text-slate-300 cursor-pointer shrink-0">
                <input type="checkbox" checked={o.value} onChange={(e) => o.set(e.target.checked)} className="accent-cyan-500" />
                {o.label}
              </label>
            ))}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              onClick={snapEndpoints}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700"
              title={`Join wall endpoints closer than ${formatLength(0.35, units)}`}
            >
              <Magnet className="w-3.5 h-3.5 text-cyan-400" />
              Snap corners
            </button>
            <button
              onClick={() => void rebuildRooms()}
              disabled={busy !== null}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 disabled:opacity-50"
              title="Recompute room polygons from the current walls (names and types are kept)"
            >
              {busy === "rooms" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5 text-cyan-400" />}
              Rebuild rooms
            </button>
            <button
              onClick={() => setShowDiagnostics(true)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700"
              title="Inspect each image-processing stage"
            >
              <Activity className="w-3.5 h-3.5" />
              Diagnostics
            </button>
            <button onClick={() => zoomAtCenter(1 / 1.25)} className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300" title="Zoom out" aria-label="Zoom out">
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
            <span className="font-mono text-slate-300 w-12 text-center">{Math.round(zoom * 100)}%</span>
            <button onClick={() => zoomAtCenter(1.25)} className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300" title="Zoom in" aria-label="Zoom in">
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={() => {
                setZoom(1);
                setPan({ x: 0, y: 0 });
              }}
              className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
              title="Fit to view"
              aria-label="Fit to view"
            >
              <Maximize2 className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {tool === "calibrate" && (
          <div className="absolute top-24 left-1/2 -translate-x-1/2 z-20 px-4 py-2.5 rounded-xl bg-[#101622]/95 border border-cyan-500/60 shadow-xl flex items-center gap-3 text-xs text-slate-200">
            <Ruler className="w-4 h-4 text-cyan-400 shrink-0" />
            <span>
              {calPointsPx.length === 0
                ? "Click the first end of a known dimension (e.g. an overall dimension line)"
                : calPointsPx.length === 1
                ? "Click the second end"
                : `Real distance (currently measures ${formatLength(calPxLen / ppm, units)}):`}
            </span>
            {calPointsPx.length === 2 && (
              <>
                <input
                  type="number"
                  step="any"
                  min="0"
                  value={calDistInput}
                  onChange={(e) => setCalDistInput(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && void applyScaleCalibration()}
                  className="w-20 px-2 py-1 rounded bg-slate-950 border border-slate-700 text-white font-mono"
                  aria-label="Real distance"
                  autoFocus
                />
                <select
                  value={calUnits}
                  onChange={(e) => setCalUnits(e.target.value as Units)}
                  className="px-1.5 py-1 rounded bg-slate-950 border border-slate-700 text-white"
                  aria-label="Distance units"
                >
                  <option value="meters">m</option>
                  <option value="centimeters">cm</option>
                  <option value="feet">ft</option>
                </select>
                <button
                  onClick={() => void applyScaleCalibration()}
                  disabled={loading}
                  className="px-3 py-1 rounded bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold disabled:opacity-50"
                >
                  Apply scale
                </button>
              </>
            )}
          </div>
        )}

        {notice && (
          <div className="absolute bottom-12 left-1/2 -translate-x-1/2 z-20 px-3 py-2 rounded-lg bg-[#101622]/95 border border-slate-700 shadow-lg text-xs text-slate-200 flex items-center gap-3">
            {notice}
            <button onClick={() => setNotice(null)} className="text-slate-400 hover:text-white" aria-label="Dismiss">
              ✕
            </button>
          </div>
        )}

        {!ownLayout && (
          <div className="absolute top-24 left-1/2 -translate-x-1/2 z-20 w-80 p-4 rounded-xl bg-[#101622]/95 border border-slate-700 shadow-xl text-xs text-slate-300 space-y-3">
            <p>
              <strong className="text-white">{floorLabel(floor)}</strong> repeats the ground floor. Give it its own drawing, or
              change a copy of the ground floor.
            </p>
            <div className="flex gap-2">
              <button
                onClick={() => setStage("upload")}
                className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold"
              >
                <UploadCloud className="w-3.5 h-3.5" />
                Upload a plan
              </button>
              <button
                onClick={editCopy}
                className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700"
              >
                <Copy className="w-3.5 h-3.5" />
                Edit a copy
              </button>
            </div>
          </div>
        )}

        <svg
          ref={svgRef}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerLeave={() => setMousePx(null)}
          onContextMenu={(e) => e.preventDefault()}
          viewBox={`0 0 ${imgW} ${imgH}`}
          className={`flex-1 min-h-0 w-full h-full select-none touch-none ${
            isPanning ? "cursor-grabbing" : tool === "pan" ? "cursor-grab" : tool === "select" ? "cursor-default" : "cursor-crosshair"
          }`}
        >
          <g transform={`translate(${pan.x} ${pan.y}) scale(${zoom})`}>
            {previewSrc && <image href={previewSrc} x={0} y={0} width={imgW} height={imgH} opacity={ownLayout ? bgOpacity : bgOpacity * 0.5} />}

            {wallsBelow.map((w) => (
              <line
                key={`below-${w.id}`}
                x1={(w.start[0] - offsetX) * ppm}
                y1={(w.start[1] - offsetY) * ppm}
                x2={(w.end[0] - offsetX) * ppm}
                y2={(w.end[1] - offsetY) * ppm}
                stroke="#fb923c"
                strokeWidth={Math.max(3 * ui, w.thickness * ppm)}
                strokeDasharray={`${8 * ui} ${6 * ui}`}
                opacity={0.45}
                pointerEvents="none"
              />
            ))}

            {showRooms &&
              iar.rooms.map((room) => {
                if (room.polygon.length < 3) return null;
                const pts = room.polygon.map((p) => `${p[0] * ppm},${p[1] * ppm}`).join(" ");
                const isSel = selection?.kind === "room" && selection.id === room.id;
                const [cx, cy] = polygonCentroid(room.polygon);
                return (
                  <g key={room.id} pointerEvents="none">
                    <polygon
                      points={pts}
                      fill={ROOM_COLORS[room.room_type] || ROOM_COLORS.other}
                      stroke={isSel ? "#22d3ee" : room.flagged ? "rgba(245,158,11,0.6)" : "rgba(148,163,184,0.35)"}
                      strokeWidth={(isSel ? 3 : 1) * ui}
                      strokeDasharray={room.flagged && !isSel ? `${6 * ui} ${4 * ui}` : undefined}
                    />
                    <text x={cx * ppm} y={cy * ppm} textAnchor="middle" fill="#e2e8f0" fontSize={13 * ui} fontWeight={600}>
                      {room.name}
                    </text>
                    <text x={cx * ppm} y={cy * ppm + 15 * ui} textAnchor="middle" fill="#94a3b8" fontSize={11 * ui}>
                      {formatArea(room.area_sqm, units)}
                    </text>
                  </g>
                );
              })}

            {iar.walls.map((w) => {
              const x1 = w.start[0] * ppm, y1 = w.start[1] * ppm, x2 = w.end[0] * ppm, y2 = w.end[1] * ppm;
              const isSel = selection?.kind === "wall" && selection.id === w.id;
              const color = isSel ? "#facc15" : w.flagged ? "#f59e0b" : w.kind !== "wall" ? "#a3e635" : w.is_exterior ? "#06b6d4" : "#818cf8";
              return (
                <g key={w.id}>
                  <line
                    x1={x1}
                    y1={y1}
                    x2={x2}
                    y2={y2}
                    stroke={color}
                    strokeWidth={Math.max(3 * ui, w.thickness * ppm)}
                    strokeLinecap={w.kind === "railing" ? "butt" : "square"}
                    strokeDasharray={w.kind === "railing" ? `${5 * ui} ${3 * ui}` : undefined}
                    opacity={0.85}
                  />
                  {isSel && (
                    <>
                      {([["start", x1, y1], ["end", x2, y2]] as const).map(([end, x, y]) => (
                        <circle
                          key={end}
                          cx={x}
                          cy={y}
                          r={7 * ui}
                          fill="#facc15"
                          stroke="#090b0f"
                          strokeWidth={2 * ui}
                          className="cursor-move"
                          onPointerDown={(ev) => {
                            if (ev.button !== 0) return;
                            ev.stopPropagation();
                            lastCoalesce.current = null;
                            setDragHandle({ wallId: w.id, endpoint: end });
                          }}
                        />
                      ))}
                      <text
                        x={(x1 + x2) / 2}
                        y={(y1 + y2) / 2 - 10 * ui}
                        textAnchor="middle"
                        fill="#facc15"
                        fontSize={12 * ui}
                        fontWeight={600}
                        pointerEvents="none"
                        stroke="#080a0e"
                        strokeWidth={3 * ui}
                        paintOrder="stroke"
                      >
                        {formatLength(wallLength(w), units)}
                      </text>
                    </>
                  )}
                </g>
              );
            })}

            {showOpenings &&
              iar.doors.map((d) => {
                const c = openingCenter(d.wall_id, d.position_ratio);
                if (!c) return null;
                const isSel = selection?.kind === "door" && selection.id === d.id;
                const half = (d.width * ppm) / 2;
                const t = Math.max(c.wall.thickness * ppm, 4 * ui);
                return (
                  <g
                    key={d.id}
                    transform={`translate(${c.x} ${c.y}) rotate(${c.ang})`}
                    className="cursor-pointer"
                    onPointerDown={(ev) => {
                      if (tool !== "select" || ev.button !== 0) return;
                      ev.stopPropagation();
                      setSelection({ kind: "door", id: d.id });
                    }}
                  >
                    <rect x={-half} y={-t / 2 - 2 * ui} width={half * 2} height={t + 4 * ui} fill="#080a0e" opacity={0.85} />
                    <rect
                      x={-half}
                      y={-t / 2}
                      width={half * 2}
                      height={t}
                      fill="rgba(16,185,129,0.35)"
                      stroke={isSel ? "#facc15" : d.flagged ? "#f59e0b" : "#10b981"}
                      strokeWidth={2 * ui}
                    />
                    <path
                      d={doorSwingPath(d, half, t)}
                      fill="none"
                      stroke={isSel ? "#facc15" : "#10b981"}
                      strokeWidth={1.2 * ui}
                      opacity={0.7}
                    />
                  </g>
                );
              })}

            {showOpenings &&
              iar.windows.map((win) => {
                const c = openingCenter(win.wall_id, win.position_ratio);
                if (!c) return null;
                const isSel = selection?.kind === "window" && selection.id === win.id;
                const half = (win.width * ppm) / 2;
                const t = Math.max(c.wall.thickness * ppm, 4 * ui);
                return (
                  <g
                    key={win.id}
                    transform={`translate(${c.x} ${c.y}) rotate(${c.ang})`}
                    className="cursor-pointer"
                    onPointerDown={(ev) => {
                      if (tool !== "select" || ev.button !== 0) return;
                      ev.stopPropagation();
                      setSelection({ kind: "window", id: win.id });
                    }}
                  >
                    <rect
                      x={-half}
                      y={-t / 2}
                      width={half * 2}
                      height={t}
                      fill="rgba(56,189,248,0.45)"
                      stroke={isSel ? "#facc15" : win.flagged ? "#f59e0b" : "#0ea5e9"}
                      strokeWidth={2 * ui}
                    />
                    <line x1={-half} y1={0} x2={half} y2={0} stroke="#e0f2fe" strokeWidth={1 * ui} />
                  </g>
                );
              })}

            {showDimensions &&
              iar.dimensions.map((dim) => (
                <text
                  key={dim.id}
                  x={dim.position[0] * ppm}
                  y={dim.position[1] * ppm}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  fill={dim.value_meters ? "#fbbf24" : "#94a3b8"}
                  fontSize={11 * ui}
                  fontWeight={600}
                  stroke="#080a0e"
                  strokeWidth={3 * ui}
                  paintOrder="stroke"
                  pointerEvents="none"
                >
                  {dim.text}
                  {dim.value_meters ? ` → ${formatLength(dim.value_meters, units)}` : ""}
                </text>
              ))}

            {iar.staircases.map((s) => {
              if (s.polygon.length < 3) return null;
              const { treads, walk } = stairSymbol(s);
              const isSel = selection?.kind === "stairs" && selection.id === s.id;
              const color = isSel ? "#facc15" : "#f472b6";
              const [[ax, ay], [bx, by]] = walk.slice(-2).map((p) => [p[0] * ppm, p[1] * ppm]);
              const angle = (Math.atan2(by - ay, bx - ax) * 180) / Math.PI;
              return (
                <g key={s.id} pointerEvents="none" stroke={color} fill="none">
                  <polygon
                    points={s.polygon.map((p) => `${p[0] * ppm},${p[1] * ppm}`).join(" ")}
                    fill="rgba(244,114,182,0.12)"
                    strokeWidth={(isSel ? 3 : s.shape === "straight" ? 1.5 : 0.5) * ui}
                  />
                  {treads.map((ring, i) => (
                    <polygon key={i} points={ring.map((p) => `${p[0] * ppm},${p[1] * ppm}`).join(" ")} strokeWidth={0.8 * ui} opacity={0.7} />
                  ))}
                  <polyline points={walk.map((p) => `${p[0] * ppm},${p[1] * ppm}`).join(" ")} strokeWidth={2 * ui} />
                  <path
                    d={`M ${-9 * ui} ${-6 * ui} L 0 0 L ${-9 * ui} ${6 * ui}`}
                    transform={`translate(${bx} ${by}) rotate(${angle})`}
                    strokeWidth={2 * ui}
                  />
                </g>
              );
            })}

            {iar.columns.map((c) => {
              const isSel = selection?.kind === "column" && selection.id === c.id;
              const r = Math.max((c.size * ppm) / 2, 3 * ui);
              const [x, y] = [c.position[0] * ppm, c.position[1] * ppm];
              const look = { fill: isSel ? "#facc15" : "#e879f9", fillOpacity: 0.8, stroke: "#080a0e", strokeWidth: 1.5 * ui, pointerEvents: "none" as const };
              return c.shape === "round" ? (
                <circle key={c.id} cx={x} cy={y} r={r} {...look} />
              ) : (
                <rect key={c.id} x={x - r} y={y - r} width={2 * r} height={2 * r} {...look} />
              );
            })}

            {stairStart && mousePx && (
              <rect
                x={Math.min(stairStart[0] * ppm, mousePx[0])}
                y={Math.min(stairStart[1] * ppm, mousePx[1])}
                width={Math.abs(mousePx[0] - stairStart[0] * ppm)}
                height={Math.abs(mousePx[1] - stairStart[1] * ppm)}
                fill="rgba(244,114,182,0.15)"
                stroke="#f472b6"
                strokeWidth={2 * ui}
                strokeDasharray={`${6 * ui} ${4 * ui}`}
                pointerEvents="none"
              />
            )}

            {drawStartPx && mousePx && tool === "draw_wall" && (
              <g pointerEvents="none">
                <line
                  x1={drawStartPx[0]}
                  y1={drawStartPx[1]}
                  x2={mousePx[0]}
                  y2={mousePx[1]}
                  stroke="#22d3ee"
                  strokeWidth={Math.max(3 * ui, iar.config.wall_thickness * ppm)}
                  strokeDasharray={`${6 * ui} ${4 * ui}`}
                  opacity={0.8}
                />
                <text
                  x={mousePx[0] + 10 * ui}
                  y={mousePx[1] - 10 * ui}
                  fill="#22d3ee"
                  fontSize={12 * ui}
                  fontWeight={600}
                  stroke="#080a0e"
                  strokeWidth={3 * ui}
                  paintOrder="stroke"
                >
                  {drawPreviewLen !== null ? formatLength(drawPreviewLen, units) : ""}
                </text>
              </g>
            )}

            {measure.length > 0 &&
              (() => {
                const from = measure[0];
                const to = measure[1] ?? (mousePx ? ([mousePx[0] / ppm, mousePx[1] / ppm] as [number, number]) : from);
                const [x1, y1, x2, y2] = [from[0] * ppm, from[1] * ppm, to[0] * ppm, to[1] * ppm];
                return (
                  <g pointerEvents="none">
                    <line x1={x1} y1={y1} x2={x2} y2={y2} stroke="#f472b6" strokeWidth={2 * ui} />
                    {[from, to].map((p, i) => (
                      <circle key={i} cx={p[0] * ppm} cy={p[1] * ppm} r={4 * ui} fill="#f472b6" stroke="#090b0f" strokeWidth={1.5 * ui} />
                    ))}
                    <text
                      x={(x1 + x2) / 2}
                      y={(y1 + y2) / 2 - 10 * ui}
                      textAnchor="middle"
                      fill="#f9a8d4"
                      fontSize={14 * ui}
                      fontWeight={700}
                      stroke="#080a0e"
                      strokeWidth={3 * ui}
                      paintOrder="stroke"
                    >
                      {formatLength(Math.hypot(to[0] - from[0], to[1] - from[1]), units)}
                    </text>
                  </g>
                );
              })()}

            {calPointsPx.map((pt, i) => (
              <circle key={`cal-${i}`} cx={pt[0]} cy={pt[1]} r={6 * ui} fill="#22d3ee" stroke="#090b0f" strokeWidth={2 * ui} pointerEvents="none" />
            ))}
            {calPointsPx.length === 2 && (
              <line
                x1={calPointsPx[0][0]}
                y1={calPointsPx[0][1]}
                x2={calPointsPx[1][0]}
                y2={calPointsPx[1][1]}
                stroke="#22d3ee"
                strokeWidth={2 * ui}
                strokeDasharray={`${5 * ui} ${3 * ui}`}
                pointerEvents="none"
              />
            )}
          </g>
        </svg>

        <div className="h-9 border-t border-slate-800/80 bg-[#0d1118] px-4 flex items-center gap-5 text-[11px] text-slate-400 shrink-0">
          <span className="flex items-center gap-1.5"><span className="w-3 h-1.5 rounded bg-cyan-500 inline-block" /> Exterior wall</span>
          <span className="flex items-center gap-1.5"><span className="w-3 h-1.5 rounded bg-indigo-400 inline-block" /> Interior wall</span>
          <span className="flex items-center gap-1.5"><span className="w-3 h-2 rounded bg-emerald-500 inline-block" /> Door</span>
          <span className="flex items-center gap-1.5"><span className="w-3 h-2 rounded bg-sky-400 inline-block" /> Window</span>
          <span className="flex items-center gap-1.5"><span className="w-3 h-2 rounded bg-pink-400 inline-block" /> Stairs</span>
          {iar.walls.some((w) => w.kind !== "wall") && (
            <span className="flex items-center gap-1.5"><span className="w-3 h-1.5 rounded bg-lime-400 inline-block" /> Railing / low wall</span>
          )}
          {iar.columns.length > 0 && (
            <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 bg-fuchsia-400 inline-block" /> Column</span>
          )}
          {wallsBelow.length > 0 && (
            <span className="flex items-center gap-1.5"><span className="w-3 h-1.5 rounded bg-orange-400 inline-block" /> {ownLayout ? "Floor below" : "Ground floor"}</span>
          )}
          <span className="flex items-center gap-1.5"><span className="w-3 h-1.5 rounded bg-amber-500 inline-block" /> Needs verification</span>
          <span className="ml-auto font-mono text-slate-500">{cursorReadout}</span>
        </div>
      </div>

      {/* Inspector */}
      <aside className="w-80 border-l border-slate-800 bg-[#0d1118] flex flex-col shrink-0 min-h-0">
        <div className="p-4 space-y-5 overflow-y-auto flex-1 min-h-0">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Recognition summary{floorCount > 1 ? ` · floor ${floor + 1}` : ""}
            </h3>
            <div className="grid grid-cols-2 gap-2 mt-2 text-xs">
              {[
                ["Walls", iar.walls.length],
                ["Rooms", iar.rooms.length],
                ["Doors", iar.doors.length],
                ["Windows", iar.windows.length],
                ["Stairs", iar.staircases.length],
                ["Columns", iar.columns.length],
              ].map(([label, n]) => (
                <div key={label} className="p-2.5 rounded-lg bg-[#131822] border border-slate-800">
                  <div className="text-slate-400">{label}</div>
                  <div className="text-base font-semibold text-white">{n}</div>
                </div>
              ))}
            </div>
            <div className="mt-2 text-[11px] text-slate-400 space-y-0.5">
              <div>
                Scale: <span className="font-mono text-slate-300">{ppm.toFixed(1)} px/m</span>{" "}
                <span className={iar.scale.source === "estimated" ? "text-amber-300" : "text-emerald-300"}>
                  ({iar.scale.source === "user" ? "calibrated" : iar.scale.source})
                </span>
              </div>
              {wallExtent && (
                <div>
                  Building extent:{" "}
                  <span className="font-mono text-slate-300">
                    {formatLength(wallExtent[0], units)} × {formatLength(wallExtent[1], units)}
                  </span>
                </div>
              )}
              {flaggedCount > 0 && <div className="text-amber-300">{flaggedCount} element(s) flagged for verification</div>}
            </div>
          </div>

          {iar.warnings.length > 0 && (
            <div className="p-3 rounded-lg bg-amber-950/40 border border-amber-800/60 space-y-1.5">
              <div className="text-xs font-semibold text-amber-300 flex items-center gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5" />
                Verification notes
              </div>
              {iar.warnings.map((w, i) => (
                <p key={i} className="text-[11px] text-amber-200/80 leading-relaxed">• {w}</p>
              ))}
            </div>
          )}

          {plan && (
            <div className="p-3.5 rounded-xl bg-[#131822] border border-slate-700 space-y-3 text-xs">
              <div>
                <span className="font-semibold text-white">Floor position</span>
                <p className="text-[11px] text-slate-400 mt-1">
                  {plan.offset_source === "user"
                    ? "Placed by you."
                    : "Placed automatically by matching walls and stairs with the floor below."}{" "}
                  Orange lines show the floor below.
                </p>
              </div>
              <div className="flex items-center gap-3">
                <div className="grid grid-cols-3 gap-1 shrink-0">
                  {(
                    [
                      ["up", ArrowUp, 0, -1, "col-start-2"],
                      ["left", ArrowLeft, -1, 0, "col-start-1 row-start-2"],
                      ["right", ArrowRight, 1, 0, "col-start-3 row-start-2"],
                      ["down", ArrowDown, 0, 1, "col-start-2 row-start-3"],
                    ] as const
                  ).map(([name, Icon, dx, dy, cell]) => (
                    <button
                      key={name}
                      onClick={() => nudgeFloor(dx, dy)}
                      aria-label={`Move this floor ${name}`}
                      title={`Move this floor ${name}`}
                      className={`w-7 h-7 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 flex items-center justify-center ${cell}`}
                    >
                      <Icon className="w-3.5 h-3.5" />
                    </button>
                  ))}
                </div>
                <div className="flex-1 space-y-2">
                  <label className="block text-[11px] text-slate-400">
                    Step
                    <select
                      value={nudge}
                      onChange={(e) => setNudge(Number(e.target.value))}
                      className="mt-1 w-full px-2 py-1 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                    >
                      {[0.01, 0.05, 0.25, 1].map((v) => (
                        <option key={v} value={v}>
                          {formatLength(v, units)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <button
                    onClick={() => void alignFloor()}
                    disabled={busy !== null}
                    className="w-full inline-flex items-center justify-center gap-1.5 px-2 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 disabled:opacity-50"
                  >
                    {busy === "align" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Magnet className="w-3.5 h-3.5 text-cyan-400" />}
                    Line up
                  </button>
                </div>
              </div>
            </div>
          )}

          {wallsEdited && (
            <div className="p-3 rounded-lg bg-cyan-950/30 border border-cyan-800/60 text-[11px] text-cyan-200">
              Walls changed. Rooms will be rebuilt from the walls when you save, or use <strong>Rebuild rooms</strong> now.
            </div>
          )}

          {!selection && (
            <p className="text-[11px] text-slate-500 leading-relaxed">
              Select a wall, room, door, window, staircase or column to edit it. Shortcuts: V select, H pan, W wall, D door, N window, S stairs,
              O column, M measure, C calibrate, Del delete, Esc cancel, Ctrl+Z undo, Ctrl+Y redo. Scroll to zoom.
            </p>
          )}

          {selectedWall && (
            <div className="p-3.5 rounded-xl bg-[#131822] border border-slate-700 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-white">Wall</span>
                <button onClick={deleteSelection} className="text-rose-400 hover:text-rose-300 p-1" title="Delete wall (Del)" aria-label="Delete wall">
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
              <SourceBadge source={selectedWall.source} confidence={selectedWall.confidence} flagged={selectedWall.flagged} />
              {selectedWall.flag_reason && <p className="text-[11px] text-amber-300/90">{selectedWall.flag_reason}</p>}
              <LengthField
                label="Length (centre line)"
                meters={round3(wallLength(selectedWall))}
                units={units}
                min={0.2}
                max={100}
                onCommit={(m) => setWallLength(selectedWall, m)}
              />
              <LengthField
                label="Thickness"
                meters={selectedWall.thickness}
                units={units}
                min={0.05}
                max={1.0}
                onCommit={(m) => updateWall(selectedWall.id, { thickness: m }, `wall-th-${selectedWall.id}`)}
              />
              <label className="block text-[11px] text-slate-400">
                Built as
                <select
                  value={selectedWall.kind}
                  onChange={(e) => updateWall(selectedWall.id, { kind: e.target.value as WallSegment["kind"] }, `wall-kind-${selectedWall.id}`)}
                  className="mt-1 w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                >
                  <option value="wall">Wall, full height</option>
                  <option value="railing">Railing</option>
                  <option value="low_wall">Low wall (parapet)</option>
                </select>
              </label>
              {selectedWall.kind !== "wall" && (
                <p className="text-[11px] text-slate-500">
                  {formatLength(iar.config.railing_height, units)} high; change it in step 3. Set the room to Balcony to leave it open to the sky.
                </p>
              )}
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={selectedWall.is_exterior}
                  onChange={(e) => updateWall(selectedWall.id, { is_exterior: e.target.checked }, `wall-ext-${selectedWall.id}`)}
                  className="accent-cyan-500"
                />
                Exterior wall
              </label>
            </div>
          )}

          {selectedRoom && (
            <div className="p-3.5 rounded-xl bg-[#131822] border border-slate-700 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-white">Room · {formatArea(selectedRoom.area_sqm, units)}</span>
                <button onClick={deleteSelection} className="text-rose-400 hover:text-rose-300 p-1" title="Delete room (Del)" aria-label="Delete room">
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
              <SourceBadge source={selectedRoom.source} confidence={selectedRoom.confidence} flagged={selectedRoom.flagged} />
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Name</label>
                <input
                  type="text"
                  value={selectedRoom.name}
                  maxLength={60}
                  onChange={(e) =>
                    commit(
                      { ...iar, rooms: iar.rooms.map((r) => (r.id === selectedRoom.id ? { ...r, name: e.target.value, source: "user", flagged: false } : r)) },
                      { coalesce: `room-name-${selectedRoom.id}` }
                    )
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white outline-none focus:border-cyan-500"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Type</label>
                <select
                  value={selectedRoom.room_type}
                  onChange={(e) =>
                    commit({
                      ...iar,
                      rooms: iar.rooms.map((r) =>
                        r.id === selectedRoom.id ? { ...r, room_type: e.target.value as RoomType, source: "user", flagged: false } : r
                      ),
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                >
                  <option value="living_room">Living room</option>
                  <option value="bedroom">Bedroom</option>
                  <option value="kitchen">Kitchen</option>
                  <option value="bathroom">Bathroom</option>
                  <option value="dining">Dining</option>
                  <option value="office">Office / study</option>
                  <option value="hallway">Hallway</option>
                  <option value="balcony">Balcony</option>
                  <option value="garage">Garage</option>
                  <option value="other">Other</option>
                </select>
              </div>
              <p className="text-[10px] text-slate-500">Room shape follows the walls. Edit walls, then rebuild rooms to change it.</p>
            </div>
          )}

          {selectedStairs && (() => {
            const b = stairBounds(selectedStairs);
            const riser = (storeyWallHeight(iar.config, floor) + iar.config.floor_thickness) / selectedStairs.steps;
            const [minAcross, minAlong] = MIN_STAIR_SIZE[selectedStairs.shape];
            const [short, long] = [b.x1 - b.x0, b.y1 - b.y0].sort((p, q) => p - q);
            const tight = short < minAcross - 0.001 || long < minAlong - 0.001;
            const setSize = (axis: 0 | 1, m: number) => {
              const [x1, y1] = axis === 0 ? [round3(b.x0 + m), b.y1] : [b.x1, round3(b.y0 + m)];
              updateStairs(selectedStairs.id, { polygon: [[b.x0, b.y0], [x1, b.y0], [x1, y1], [b.x0, y1]] });
            };
            return (
              <div className="p-3.5 rounded-xl bg-[#131822] border border-slate-700 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-white">
                    Stairs · {formatLength(b.x1 - b.x0, units)} × {formatLength(b.y1 - b.y0, units)}
                  </span>
                  <button onClick={deleteSelection} className="text-rose-400 hover:text-rose-300 p-1" title="Delete stairs (Del)" aria-label="Delete stairs">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
                <SourceBadge source={selectedStairs.source} confidence={selectedStairs.confidence} />
                <div className="grid grid-cols-2 gap-2">
                  <label className="block text-[11px] text-slate-400">
                    Shape
                    <select
                      value={selectedStairs.shape}
                      onChange={(e) => updateStairs(selectedStairs.id, { shape: e.target.value as StaircaseElement["shape"] })}
                      className="mt-1 w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                    >
                      <option value="straight">Straight</option>
                      <option value="l_shaped">L-shaped</option>
                      <option value="u_shaped">U-shaped</option>
                      <option value="spiral">Spiral</option>
                    </select>
                  </label>
                  {selectedStairs.shape !== "straight" && (
                    <label className="block text-[11px] text-slate-400">
                      Turns
                      <select
                        value={selectedStairs.turn}
                        onChange={(e) => updateStairs(selectedStairs.id, { turn: e.target.value as StaircaseElement["turn"] })}
                        className="mt-1 w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                      >
                        <option value="right">Right going up</option>
                        <option value="left">Left going up</option>
                      </select>
                    </label>
                  )}
                  <LengthField label="Size across" meters={round3(b.x1 - b.x0)} units={units} min={0.5} max={10} onCommit={(m) => setSize(0, m)} />
                  <LengthField label="Size down" meters={round3(b.y1 - b.y0)} units={units} min={0.5} max={10} onCommit={(m) => setSize(1, m)} />
                </div>
                <p className={`text-[11px] ${tight ? "text-amber-300" : "text-slate-500"}`}>
                  Flights are {formatLength(flightWidth(selectedStairs), units)} wide.
                  {tight
                    ? ` This shape needs at least ${formatLength(minAcross, units)} × ${formatLength(minAlong, units)}.`
                    : ""}
                </p>
                <label className="block text-[11px] text-slate-400">
                  {selectedStairs.shape === "straight" ? "Goes up towards" : selectedStairs.shape === "spiral" ? "Leaves at the top towards" : "Starts off towards"}
                  <select
                    value={selectedStairs.direction}
                    onChange={(e) => updateStairs(selectedStairs.id, { direction: e.target.value as StaircaseElement["direction"] })}
                    className="mt-1 w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                  >
                    <option value="north">Top of the drawing</option>
                    <option value="south">Bottom of the drawing</option>
                    <option value="west">Left</option>
                    <option value="east">Right</option>
                  </select>
                </label>
                <label className="block text-[11px] text-slate-400">
                  Number of steps
                  <input
                    type="number"
                    min={2}
                    max={40}
                    value={selectedStairs.steps}
                    onChange={(e) => {
                      const n = Math.round(Number(e.target.value));
                      if (n >= 2 && n <= 40) updateStairs(selectedStairs.id, { steps: n });
                    }}
                    className="mt-1 w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white font-mono"
                  />
                </label>
                <p className={`text-[11px] ${riser > 0.22 ? "text-amber-300" : "text-slate-500"}`}>
                  Each step rises {formatLength(riser, units)}.{riser > 0.22 ? " That is steep; most stairs use 15 to 20 cm." : ""}
                </p>
                {floor > 0 && floor === floorCount - 1 && (
                  <p className="text-[11px] text-slate-500">
                    This is the top floor, so this flight marks where the stairs arrive and is not built again.
                  </p>
                )}
                {selectedStairs.source === "detected" && (
                  <p className="text-[11px] text-slate-500">The drawing does not say which end is the bottom. Check the direction.</p>
                )}
              </div>
            );
          })()}

          {selectedColumn && (
            <div className="p-3.5 rounded-xl bg-[#131822] border border-slate-700 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-white">Column</span>
                <button onClick={deleteSelection} className="text-rose-400 hover:text-rose-300 p-1" title="Delete column (Del)" aria-label="Delete column">
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <LengthField
                  label={selectedColumn.shape === "round" ? "Diameter" : "Side"}
                  meters={selectedColumn.size}
                  units={units}
                  min={0.08}
                  max={2}
                  onCommit={(m) => updateColumn(selectedColumn.id, { size: m })}
                />
                <label className="block text-[11px] text-slate-400">
                  Shape
                  <select
                    value={selectedColumn.shape}
                    onChange={(e) => updateColumn(selectedColumn.id, { shape: e.target.value as ColumnElement["shape"] })}
                    className="mt-1 w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                  >
                    <option value="square">Square</option>
                    <option value="round">Round</option>
                  </select>
                </label>
                {([0, 1] as const).map((axis) => (
                  <LengthField
                    key={axis}
                    label={axis === 0 ? "From the left" : "From the top"}
                    meters={selectedColumn.position[axis]}
                    units={units}
                    min={-50}
                    max={200}
                    onCommit={(m) =>
                      updateColumn(selectedColumn.id, {
                        position: axis === 0 ? [m, selectedColumn.position[1]] : [selectedColumn.position[0], m],
                      })
                    }
                  />
                ))}
              </div>
              <p className="text-[11px] text-slate-500">Reaches from this floor to the top of its walls. Its strength is not calculated.</p>
            </div>
          )}

          {selectedDoor && (() => {
            const [lo, hi] = ratioRange(selectedDoor.wall_id, selectedDoor.width);
            return (
              <div className="p-3.5 rounded-xl bg-[#131822] border border-slate-700 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-white">Door</span>
                  <button onClick={deleteSelection} className="text-rose-400 hover:text-rose-300 p-1" title="Delete door (Del)" aria-label="Delete door">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
                <SourceBadge source={selectedDoor.source} confidence={selectedDoor.confidence} flagged={selectedDoor.flagged} />
                <div className="grid grid-cols-2 gap-2">
                  <LengthField
                    label="Width"
                    meters={selectedDoor.width}
                    units={units}
                    min={0.4}
                    max={7.0}
                    onCommit={(m) => updateDoor(selectedDoor.id, { width: m, flagged: false }, `door-w-${selectedDoor.id}`)}
                  />
                  <LengthField
                    label="Height"
                    meters={selectedDoor.height}
                    units={units}
                    min={1.5}
                    max={Math.max(1.6, storeyWallHeight(iar.config, floor) - 0.05)}
                    onCommit={(m) => updateDoor(selectedDoor.id, { height: m }, `door-h-${selectedDoor.id}`)}
                  />
                </div>
                <label className="block text-[11px] text-slate-400">
                  Type
                  <select
                    value={selectedDoor.style === "garage" || selectedDoor.style === "opening" ? selectedDoor.style : "standard"}
                    onChange={(e) => {
                      const style = e.target.value as DoorElement["style"];
                      updateDoor(
                        selectedDoor.id,
                        { style, flagged: false, ...(style === "standard" ? { swing_direction: "left_in" } : { swing_direction: "sliding" }) },
                        `door-type-${selectedDoor.id}`
                      );
                    }}
                    className="mt-1 w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                  >
                    <option value="standard">Door</option>
                    <option value="garage">Garage door</option>
                    <option value="opening">Opening without a door</option>
                  </select>
                </label>
                <div className={selectedDoor.style === "garage" || selectedDoor.style === "opening" ? "hidden" : undefined}>
                  <label className="block text-[11px] text-slate-400 mb-1">Swing</label>
                  <select
                    value={selectedDoor.swing_direction}
                    onChange={(e) => updateDoor(selectedDoor.id, { swing_direction: e.target.value as DoorElement["swing_direction"] }, `door-sw-${selectedDoor.id}`)}
                    className="w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                  >
                    <option value="left_in">Left hinge, opens in</option>
                    <option value="right_in">Right hinge, opens in</option>
                    <option value="left_out">Left hinge, opens out</option>
                    <option value="right_out">Right hinge, opens out</option>
                    <option value="double">Double</option>
                    <option value="sliding">Sliding</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">
                    Position along wall ({Math.round(selectedDoor.position_ratio * 100)}%)
                  </label>
                  <input
                    type="range"
                    min={lo}
                    max={hi}
                    step={0.005}
                    value={clamp(selectedDoor.position_ratio, lo, hi)}
                    onChange={(e) => updateDoor(selectedDoor.id, { position_ratio: Number(e.target.value) }, `door-pos-${selectedDoor.id}`)}
                    className="w-full accent-emerald-500"
                  />
                </div>
              </div>
            );
          })()}

          {selectedWindow && (() => {
            const [lo, hi] = ratioRange(selectedWindow.wall_id, selectedWindow.width);
            return (
              <div className="p-3.5 rounded-xl bg-[#131822] border border-slate-700 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-white">Window</span>
                  <button onClick={deleteSelection} className="text-rose-400 hover:text-rose-300 p-1" title="Delete window (Del)" aria-label="Delete window">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
                <SourceBadge source={selectedWindow.source} confidence={selectedWindow.confidence} flagged={selectedWindow.flagged} />
                <div className="grid grid-cols-2 gap-2">
                  <LengthField
                    label="Width"
                    meters={selectedWindow.width}
                    units={units}
                    min={0.3}
                    max={6.0}
                    onCommit={(m) => updateWindow(selectedWindow.id, { width: m, flagged: false }, `win-w-${selectedWindow.id}`)}
                  />
                  <LengthField
                    label="Height"
                    meters={selectedWindow.height}
                    units={units}
                    min={0.3}
                    max={Math.max(0.4, storeyWallHeight(iar.config, floor) - selectedWindow.sill_height - 0.05)}
                    onCommit={(m) => updateWindow(selectedWindow.id, { height: m }, `win-h-${selectedWindow.id}`)}
                  />
                  <LengthField
                    label="Sill height"
                    meters={selectedWindow.sill_height}
                    units={units}
                    min={0}
                    max={Math.max(0, storeyWallHeight(iar.config, floor) - selectedWindow.height - 0.05)}
                    onCommit={(m) => updateWindow(selectedWindow.id, { sill_height: m }, `win-s-${selectedWindow.id}`)}
                  />
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Type</label>
                    <select
                      value={selectedWindow.style}
                      onChange={(e) => updateWindow(selectedWindow.id, { style: e.target.value as WindowElement["style"] }, `win-st-${selectedWindow.id}`)}
                      className="w-full px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                    >
                      <option value="casement">Casement</option>
                      <option value="sliding">Sliding</option>
                      <option value="fixed">Fixed</option>
                      <option value="picture">Picture</option>
                      <option value="bay">Bay</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">
                    Position along wall ({Math.round(selectedWindow.position_ratio * 100)}%)
                  </label>
                  <input
                    type="range"
                    min={lo}
                    max={hi}
                    step={0.005}
                    value={clamp(selectedWindow.position_ratio, lo, hi)}
                    onChange={(e) => updateWindow(selectedWindow.id, { position_ratio: Number(e.target.value) }, `win-pos-${selectedWindow.id}`)}
                    className="w-full accent-sky-400"
                  />
                </div>
              </div>
            );
          })()}
        </div>

        <div className="p-4 border-t border-slate-800 space-y-2 bg-[#0b0e14] shrink-0">
          <button
            onClick={() => void save()}
            disabled={loading || busy !== null || !dirty}
            className="w-full inline-flex items-center justify-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-white border border-slate-700 disabled:opacity-40"
          >
            {busy === "save" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5 text-cyan-400" />}
            {dirty ? "Save 2D edits" : "All edits saved"}
          </button>
          <button
            onClick={() => void handleContinue()}
            disabled={loading || busy !== null}
            className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg text-xs font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950 transition disabled:opacity-50"
          >
            {loading || busy ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <>
                {dirty ? "Save and configure building" : "Configure building"}
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </div>
      </aside>

      {showVersions && (
        <VersionHistoryModal
          projectId={project.id}
          restoring={loading}
          onRestore={(id) => void handleRestore(id)}
          onClose={() => setShowVersions(false)}
        />
      )}
      {showDiagnostics && <DiagnosticsModal projectId={project.id} floor={sheetFloor} onClose={() => setShowDiagnostics(false)} />}
    </div>
  );
}
