"use client";

import React, { useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  CircleDashed,
  FileStack,
  Info,
  Layers,
  Loader2,
  Plus,
  RefreshCw,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { api } from "@/lib/api";
import { MAX_FLOORS, floorLabel, floorPlan, hasOwnLayout } from "@/lib/floors";
import { BUSY_STATUSES, useProjectStore } from "@/stores/useProjectStore";
import type { FloorSource } from "@/types/architecture";

const ALLOWED_EXTS = [".jpg", ".jpeg", ".png", ".pdf", ".dxf", ".dwg"];
const MAX_BYTES = 50 * 1024 * 1024;

const FORMAT_NOTES: Record<FloorSource["source_type"], string> = {
  image: "Raster drawing: walls, doors and windows are found with classical computer vision; room labels and dimensions with OCR.",
  pdf: "PDF: vector line work is read directly when present; scanned pages are rendered and processed like images.",
  dxf: "DXF: lines, polylines, arcs, text and layers are read directly. Units come from $INSUNITS when set.",
  dwg: "DWG: converted to DXF with a server-side converter before processing.",
};

const BUTTON =
  "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 disabled:opacity-50";

function checkFile(file: File): string | null {
  const ext = "." + (file.name.split(".").pop()?.toLowerCase() || "");
  if (!ALLOWED_EXTS.includes(ext)) return `Unsupported file type "${ext}". Upload a JPG, PNG, PDF or DXF drawing.`;
  if (file.size === 0) return "The selected file is empty.";
  if (file.size > MAX_BYTES) return "The file is larger than the 50 MB limit.";
  return null;
}

/** Click or drop target for one drawing. */
function DropZone({
  label,
  title,
  hint,
  large,
  busy,
  disabled,
  onFile,
}: {
  label: string;
  title: string;
  hint: string;
  large?: boolean;
  busy: boolean;
  disabled: boolean;
  onFile: (file: File) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const Icon = busy ? Loader2 : UploadCloud;
  return (
    <div
      role="button"
      tabIndex={0}
      aria-label={label}
      aria-disabled={disabled}
      onKeyDown={(e) => {
        if ((e.key === "Enter" || e.key === " ") && !disabled) {
          e.preventDefault();
          inputRef.current?.click();
        }
      }}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const f = e.dataTransfer.files?.[0];
        if (f && !disabled) onFile(f);
      }}
      onClick={() => !disabled && inputRef.current?.click()}
      className={`cursor-pointer rounded-xl border-2 border-dashed text-center transition outline-none focus-visible:border-cyan-400 flex flex-col items-center justify-center ${
        large ? "p-10" : "p-4 h-full min-h-28"
      } ${over ? "border-cyan-400 bg-cyan-950/20" : "border-slate-700/80 bg-[#0d1118] hover:border-slate-500"} ${
        disabled ? "opacity-60 cursor-not-allowed" : ""
      }`}
    >
      <input
        ref={inputRef}
        type="file"
        aria-label={`${label} (file)`}
        accept={ALLOWED_EXTS.join(",")}
        className="hidden"
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) onFile(f);
        }}
      />
      <Icon className={`${large ? "w-9 h-9 mb-3" : "w-5 h-5 mb-1.5"} text-cyan-400 ${busy ? "animate-spin" : ""}`} />
      <p className={`${large ? "text-sm" : "text-xs"} font-medium text-slate-200`}>{busy ? "Uploading and checking…" : title}</p>
      <p className="text-[11px] text-slate-500 mt-1">{hint}</p>
    </div>
  );
}

export default function UploadStage() {
  const { project, iar, loadProject, runAnalysis, savePendingEdits, saveIARAndConfig, setStage } = useProjectStore();
  /** Cards added here for floors the building does not have yet. */
  const [extraFloors, setExtraFloors] = useState(0);
  const [working, setWorking] = useState<number | "all" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  if (!project) return null;

  const sources = new Map(project.floors.map((f) => [f.floor, f]));
  const ground = sources.get(0);
  const busy = BUSY_STATUSES.includes(project.status);
  const locked = busy || working !== null;
  const builtFloors = iar?.config.num_floors ?? 1;
  const floorCount = Math.min(MAX_FLOORS, Math.max(builtFloors, ...project.floors.map((f) => f.floor + 1)) + extraFloors);
  const pending = project.floors.filter((f) => !f.analyzed);
  const morePages = ground?.source_type === "pdf" ? ground.page_count - ground.page_index - 1 : 0;
  const pagesUnused = Array.from({ length: Math.min(morePages, MAX_FLOORS - 1) }, (_, i) => i + 1).some((f) => !sources.has(f));

  /** Runs a change on the server, then shows the result without leaving this step. */
  const run = async (floor: number | "all", action: () => Promise<unknown>) => {
    setProblem(null);
    setWorking(floor);
    try {
      // Other floors may have unsaved edits that the reload below would drop
      if (!(await savePendingEdits(project.id))) throw new Error("Your 2D edits could not be saved, so nothing was changed.");
      await action();
      await loadProject(project.id, true);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setWorking(null);
    }
  };

  const discardWarning = (floor: number) =>
    floor === 0 && iar
      ? project.floors.length > 1 || iar.config.num_floors > 1
        ? "This discards the analysis and 2D edits of every floor, because all floors are placed relative to this one. The other floors' drawings are kept. Continue?"
        : "This discards the current analysis, 2D edits and 3D model. Continue?"
      : iar && floorPlan(iar, floor)
      ? `This discards the analysis and 2D edits of floor ${floor + 1}. Other floors are not changed. Continue?`
      : null;

  const confirmed = (message: string | null) => !message || window.confirm(message);

  const upload = (floor: number, file: File) => {
    const invalid = checkFile(file);
    if (invalid) return setProblem(invalid);
    if (!confirmed(discardWarning(floor))) return;
    void run(floor, async () => {
      await api.uploadFile(file, project.id, floor);
      setExtraFloors((n) => (floor >= floorCount - n ? Math.max(0, floorCount - 1 - floor) : n));
    });
  };

  const removeDrawing = (floor: number) => {
    if (!confirmed(discardWarning(floor) ?? `Remove the drawing of floor ${floor + 1}?`)) return;
    void run(floor, () => api.removeSource(project.id, floor));
  };

  const choosePage = (floor: number, page: number) => {
    if (!confirmed(discardWarning(floor))) return;
    void run(floor, () => api.choosePdfPage(project.id, floor, page));
  };

  const setFloorCount = (count: number) => {
    if (!iar) return;
    void run(count - 1, async () => {
      if (!(await saveIARAndConfig(project.id, { config: { ...iar.config, num_floors: count } })))
        throw new Error(useProjectStore.getState().error ?? "The number of floors could not be changed.");
      setExtraFloors(0);
    });
  };

  const analyze = async (floor?: number) => {
    const message =
      floor !== undefined && sources.get(floor)?.analyzed
        ? `Read this drawing again? Your 2D edits on floor ${floor + 1} will be replaced.`
        : floor === undefined && pending.length === 0
        ? "Read every drawing again? Your 2D edits on these floors will be replaced."
        : null;
    if (!confirmed(message)) return;
    setProblem(null);
    setWorking(floor ?? "all");
    try {
      if (!(await savePendingEdits(project.id))) return;
      if (!(await runAnalysis(project.id, floor))) {
        // Shown here, next to the drawings, instead of in the page banner
        const store = useProjectStore.getState();
        setProblem(store.error || store.project?.error_message || "Analysis failed");
        store.setError(null);
      }
    } finally {
      setWorking(null);
    }
  };

  const renderFloor = (floor: number) => {
    const source = sources.get(floor);
    const inBuilding = floor < builtFloors;
    const preview = api.previewUrl(source?.preview_url);
    const uploading = working === floor && !busy;
    const topFloor = floor === floorCount - 1 && floor > 0;
    const unconfirmed = floor >= builtFloors && !source;

    const status = source?.error
      ? { icon: AlertTriangle, cls: "text-rose-300", text: "Could not be read" }
      : source?.analyzed
      ? { icon: CheckCircle2, cls: "text-emerald-300", text: inBuilding ? "Read" : "Read, not built (see Configure)" }
      : source
      ? { icon: CircleDashed, cls: "text-amber-300", text: "Not read yet" }
      : unconfirmed
      ? { icon: CircleDashed, cls: "text-slate-400", text: "Not part of the building yet" }
      : iar && hasOwnLayout(iar, floor)
      ? { icon: Layers, cls: "text-cyan-300", text: "Edited copy of the ground floor" }
      : { icon: Layers, cls: "text-slate-400", text: "Repeats the ground floor" };

    return (
      <section
        key={floor}
        aria-label={floorLabel(floor)}
        className="rounded-xl border border-slate-800 bg-[#0e1219] p-4 grid gap-4 sm:grid-cols-[11rem_1fr]"
      >
        {source ? (
          <div className="h-32 rounded-lg border border-slate-800 bg-white p-2 flex items-center justify-center overflow-hidden">
            {preview ? (
              <img
                src={`${preview}${preview.includes("?") ? "&" : "?"}v=${encodeURIComponent(project.updated_at)}`}
                alt={`Plan of ${floorLabel(floor)}`}
                className="max-h-full max-w-full object-contain"
              />
            ) : (
              <span className="text-[11px] text-slate-500 text-center">Preview appears after analysis</span>
            )}
          </div>
        ) : (
          <DropZone
            label={`Upload a plan for ${floorLabel(floor)}`}
            title="Upload its plan"
            hint="Click or drop a file"
            busy={uploading}
            disabled={locked}
            onFile={(f) => upload(floor, f)}
          />
        )}

        <div className="min-w-0 flex flex-col gap-2">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h3 className="text-sm font-semibold text-white">{floorLabel(floor)}</h3>
              {source && <p className="text-xs text-slate-400 truncate">{source.filename}</p>}
            </div>
            <span className={`inline-flex items-center gap-1.5 text-xs shrink-0 ${status.cls}`}>
              <status.icon className="w-3.5 h-3.5" />
              {status.text}
            </span>
          </div>

          {source ? (
            <p className="text-xs text-slate-500">{FORMAT_NOTES[source.source_type]}</p>
          ) : (
            <p className="text-xs text-slate-500">
              {unconfirmed
                ? iar
                  ? "Upload a plan for this floor, or repeat the ground-floor layout."
                  : "Upload a plan for this floor. To repeat the ground floor instead, set the number of floors after analysis."
                : "Upload a plan to give this floor its own layout."}
            </p>
          )}
          {source?.error && <p className="text-xs text-rose-300">{source.error}</p>}

          {source && source.page_count > 1 && (
            <label className="flex items-center gap-2 text-xs text-slate-300">
              PDF page
              <select
                value={source.page_index + 1}
                disabled={locked}
                onChange={(e) => choosePage(floor, Number(e.target.value))}
                className="px-2 py-1 rounded bg-slate-950 border border-slate-700 text-white disabled:opacity-50"
              >
                {Array.from({ length: source.page_count }, (_, i) => (
                  <option key={i} value={i + 1}>
                    {i + 1} of {source.page_count}
                  </option>
                ))}
              </select>
            </label>
          )}

          <div className="flex flex-wrap gap-2 mt-auto">
            {source && (
              <>
                <ReplaceButton label={floorLabel(floor)} busy={uploading} disabled={locked} onFile={(f) => upload(floor, f)} />
                {(floor === 0 ? iar : ground?.analyzed) && (
                  <button type="button" className={BUTTON} disabled={locked} onClick={() => void analyze(floor)}>
                    {source.analyzed ? "Read again" : "Read this drawing"}
                  </button>
                )}
                <button
                  type="button"
                  className={`${BUTTON} hover:text-rose-300`}
                  disabled={locked}
                  onClick={() => removeDrawing(floor)}
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Remove drawing
                </button>
              </>
            )}
            {unconfirmed && iar && (
              <button type="button" className={BUTTON} disabled={locked} onClick={() => setFloorCount(floor + 1)}>
                <Layers className="w-3.5 h-3.5" />
                Repeat ground floor
              </button>
            )}
            {topFloor && !source && (
              <button
                type="button"
                className={`${BUTTON} hover:text-rose-300`}
                disabled={locked}
                onClick={() => (extraFloors > 0 ? setExtraFloors((n) => n - 1) : setFloorCount(floor))}
              >
                <Trash2 className="w-3.5 h-3.5" />
                Remove floor
              </button>
            )}
          </div>
        </div>
      </section>
    );
  };

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-5">
      <div>
        <h2 className="text-lg font-semibold text-white">Upload the floor plans</h2>
        <p className="text-sm text-slate-400 mt-1">
          One drawing per floor, starting with the ground floor. JPG, PNG, PDF and DXF work; DWG needs a converter on the
          server. Floors may be drawn at different scales and positions.
        </p>
      </div>

      {problem && (
        <div role="alert" className="p-4 rounded-xl bg-rose-950/60 border border-rose-800 text-rose-200 text-sm flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
          <div>{problem}</div>
        </div>
      )}

      {!ground ? (
        <DropZone
          large
          label="Choose the ground-floor plan"
          title="Drag & drop the ground-floor plan here, or click to browse"
          hint="JPG · PNG · PDF · DXF (DWG with server converter) · max 50 MB"
          busy={working === 0}
          disabled={locked}
          onFile={(f) => upload(0, f)}
        />
      ) : (
        <>
          {project.status === "error" && project.error_message && !problem && (
            <div className="p-3 rounded-lg bg-rose-950/40 border border-rose-900 text-xs text-rose-200">
              Last analysis failed: {project.error_message}
            </div>
          )}
          {pagesUnused && (
            <div className="p-3 rounded-lg bg-cyan-950/30 border border-cyan-800/60 text-xs text-cyan-100 flex items-center justify-between gap-3">
              <span className="flex items-center gap-2">
                <FileStack className="w-4 h-4 text-cyan-400 shrink-0" />
                This PDF has {morePages} more page{morePages === 1 ? "" : "s"}. If each page shows a floor, use them for the
                floors above. You can change pages afterwards.
              </span>
              <button type="button" className={BUTTON} disabled={locked} onClick={() => void run("all", () => api.floorsFromPdf(project.id))}>
                Use pages as floors
              </button>
            </div>
          )}

          {Array.from({ length: floorCount }, (_, floor) => renderFloor(floor))}

          {floorCount < MAX_FLOORS && (
            <button
              type="button"
              disabled={locked}
              onClick={() => setExtraFloors((n) => n + 1)}
              className="w-full py-3 rounded-xl border border-dashed border-slate-700 hover:border-cyan-500/60 text-sm text-slate-300 hover:text-white inline-flex items-center justify-center gap-2 disabled:opacity-50"
            >
              <Plus className="w-4 h-4 text-cyan-400" />
              Add floor {floorCount + 1}
            </button>
          )}

          <div className="flex flex-wrap items-center justify-between pt-1 gap-4">
            <p className="text-xs text-slate-500 flex items-center gap-2">
              <Info className="w-3.5 h-3.5 shrink-0" />
              {pending.length > 0 && iar
                ? "Floors you already edited are not changed."
                : pending.length > 0
                ? "Analysis usually takes a few seconds per drawing."
                : "All drawings have been read."}
            </p>
            <div className="flex items-center gap-2">
              {iar && (
                <button
                  type="button"
                  onClick={() => setStage("analyze")}
                  className="px-4 py-2.5 rounded-lg text-sm font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700"
                >
                  Continue to review
                </button>
              )}
              <button
                type="button"
                onClick={() => void analyze()}
                disabled={locked}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg text-sm font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950 transition shadow-lg shadow-cyan-500/20 disabled:opacity-50"
              >
                {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
                {busy
                  ? "Analyzing…"
                  : pending.length === 0
                  ? "Read all again"
                  : pending.length === 1
                  ? "Analyze drawing"
                  : `Analyze ${pending.length} drawings`}
                {!busy && <ArrowRight className="w-4 h-4" />}
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function ReplaceButton({
  label,
  busy,
  disabled,
  onFile,
}: {
  label: string;
  busy: boolean;
  disabled: boolean;
  onFile: (file: File) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  return (
    <button type="button" className={BUTTON} disabled={disabled} onClick={() => ref.current?.click()}>
      {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
      Replace
      <input
        ref={ref}
        type="file"
        aria-label={`Replace the plan of ${label}`}
        accept={ALLOWED_EXTS.join(",")}
        className="hidden"
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) onFile(f);
        }}
      />
    </button>
  );
}
