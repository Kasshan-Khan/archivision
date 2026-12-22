"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ArrowLeft, ArrowRight, Box, CheckCircle2, Info, Loader2, Ruler } from "lucide-react";
import { useProjectStore } from "@/stores/useProjectStore";
import { MAX_FLOORS, hasOwnLayout, storeyWallHeight } from "@/lib/floors";
import { formatLength, fromDisplay, inputStep, toDisplay, unitSuffix } from "@/lib/units";
import type { ArchitecturalConfig, Units } from "@/types/architecture";

type LengthKey =
  | "wall_height"
  | "ceiling_height"
  | "wall_thickness"
  | "floor_thickness"
  | "door_height"
  | "window_height"
  | "window_sill_height"
  | "railing_height";

const LENGTH_FIELDS: { key: LengthKey; label: string; hint: string; min: number; max: number }[] = [
  { key: "wall_height", label: "Wall height", hint: "Floor to top of wall, for every storey not set below", min: 1.8, max: 8 },
  { key: "ceiling_height", label: "Ceiling height", hint: "Finished floor to ceiling", min: 1.8, max: 8 },
  { key: "floor_thickness", label: "Floor slab thickness", hint: "Between storeys / foundation", min: 0.06, max: 1 },
  { key: "door_height", label: "Door height", hint: "Applied to all detected doors", min: 1.5, max: 4 },
  { key: "window_height", label: "Window height", hint: "Applied to all detected windows", min: 0.3, max: 3.5 },
  { key: "window_sill_height", label: "Window sill height", hint: "Floor to bottom of window", min: 0, max: 2.5 },
  { key: "railing_height", label: "Railing height", hint: "Balconies, terraces, stairs and low walls", min: 0.5, max: 2 },
  { key: "wall_thickness", label: "Default wall thickness", hint: "Used for walls you draw; detected walls keep their measured thickness", min: 0.05, max: 1 },
];

function validate(cfg: ArchitecturalConfig): string[] {
  const errs: string[] = [];
  for (const f of LENGTH_FIELDS) {
    const v = cfg[f.key];
    if (!Number.isFinite(v) || v < f.min || v > f.max) {
      errs.push(`${f.label} must be between ${formatLength(f.min, cfg.units)} and ${formatLength(f.max, cfg.units)}.`);
    }
  }
  if (cfg.ceiling_height > cfg.wall_height) errs.push("Ceiling height cannot exceed wall height.");
  if (cfg.door_height > cfg.wall_height - 0.05) errs.push("Door height must be lower than the wall height.");
  if (cfg.window_sill_height + cfg.window_height > cfg.wall_height - 0.05)
    errs.push("Window sill height + window height must fit below the wall height.");
  const needed = Math.max(cfg.door_height, cfg.window_sill_height + cfg.window_height) + 0.05;
  for (const [floor, h] of Object.entries(cfg.floor_wall_heights ?? {})) {
    if (Number(floor) >= cfg.num_floors) continue;
    if (!(h >= 1.8 && h <= 8)) errs.push(`Wall height of floor ${Number(floor) + 1} must be between ${formatLength(1.8, cfg.units)} and ${formatLength(8, cfg.units)}.`);
    else if (h < needed) errs.push(`The walls of floor ${Number(floor) + 1} are too low for the doors and windows (at least ${formatLength(needed, cfg.units)}).`);
  }
  if (!Number.isInteger(cfg.num_floors) || cfg.num_floors < 1 || cfg.num_floors > 10)
    errs.push("Number of floors must be a whole number from 1 to 10.");
  if (cfg.roof_type !== "flat" && !(cfg.roof_pitch_deg >= 5 && cfg.roof_pitch_deg <= 60))
    errs.push("Roof pitch must be between 5° and 60°.");
  return errs;
}

/** Number input showing a metre value in display units; keeps the raw text while focused. */
function UnitInput({
  id,
  meters,
  units,
  min,
  max,
  onChange,
}: {
  id: string;
  meters: number;
  units: Units;
  min: number;
  max: number;
  onChange: (meters: number) => void;
}) {
  const [text, setText] = useState(String(toDisplay(meters, units)));
  const focused = useRef(false);
  useEffect(() => {
    if (!focused.current) setText(String(toDisplay(meters, units)));
  }, [meters, units]);
  return (
    <input
      id={id}
      type="number"
      step={inputStep(units)}
      min={toDisplay(min, units)}
      max={toDisplay(max, units)}
      value={text}
      onFocus={() => (focused.current = true)}
      onBlur={() => {
        focused.current = false;
        setText(String(toDisplay(meters, units)));
      }}
      onChange={(e) => {
        setText(e.target.value);
        const v = Number(e.target.value);
        if (e.target.value.trim() !== "" && Number.isFinite(v)) onChange(fromDisplay(v, units));
      }}
      className="w-full px-3 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-sm text-white font-mono outline-none focus:border-cyan-500"
    />
  );
}

export default function ConfigStage() {
  const { project, iar, loading, setStage, saveIARAndConfig, generateAndLoad3D } = useProjectStore();
  const [cfg, setCfg] = useState<ArchitecturalConfig | null>(iar?.config ?? null);
  const [touched, setTouched] = useState(false);

  useEffect(() => {
    if (iar?.config && !touched) setCfg(iar.config);
  }, [iar, touched]);

  const errors = useMemo(() => (cfg ? validate(cfg) : []), [cfg]);

  if (!project || !iar || !cfg) {
    return (
      <div className="p-8 text-center text-slate-400 text-sm">
        Run floor plan analysis first to configure the building.
      </div>
    );
  }

  const units = cfg.units;
  const suffix = unitSuffix(units);

  const update = (patch: Partial<ArchitecturalConfig>) => {
    setTouched(true);
    setCfg((prev) => (prev ? { ...prev, ...patch, source: "user" } : prev));
  };

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (errors.length) return;
    // Heights of floors that are no longer built would only cause confusing errors later
    const heights = Object.fromEntries(Object.entries(cfg.floor_wall_heights ?? {}).filter(([f]) => Number(f) < cfg.num_floors));
    const saved = await saveIARAndConfig(project.id, { iar, config: { ...cfg, floor_wall_heights: heights } });
    if (!saved) return;
    setTouched(false);
    await generateAndLoad3D(project.id);
  };

  const upper = Array.from({ length: Math.max(0, Math.min(MAX_FLOORS, cfg.num_floors || 1) - 1) }, (_, i) => i + 1);
  const repeated = upper.filter((f) => !hasOwnLayout(iar, f)).map((f) => f + 1);
  const unused = iar.floor_plans.filter((p) => p.floor >= cfg.num_floors).map((p) => p.floor + 1);
  const scale = iar.scale;
  const dimsWithValues = iar.dimensions.filter((d) => d.value_meters);

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-white">Building configuration</h2>
          <p className="text-sm text-slate-400 mt-1">
            A 2D plan has no vertical information. Heights below are assumptions you control; plan
            dimensions come from the drawing scale.
          </p>
        </div>
        <button
          onClick={() => setStage("analyze")}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 shrink-0"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back to 2D review
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div
          className={`p-4 rounded-xl border ${
            scale.calibrated ? "bg-emerald-950/30 border-emerald-800/60" : "bg-amber-950/30 border-amber-800/60"
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-300 flex items-center gap-1.5">
              <Ruler className="w-4 h-4 text-cyan-400" />
              Drawing scale
            </span>
            <span
              className={`text-[11px] px-2 py-0.5 rounded-full font-medium ${
                scale.source === "user"
                  ? "bg-emerald-500/20 text-emerald-300"
                  : scale.source === "detected"
                  ? "bg-cyan-500/20 text-cyan-300"
                  : "bg-amber-500/20 text-amber-300"
              }`}
            >
              {scale.source === "user" ? "Set by you" : scale.source === "detected" ? "Detected" : "Estimated"}
            </span>
          </div>
          <div className="mt-2 text-sm text-white font-mono">{scale.pixels_per_meter.toFixed(1)} px per metre</div>
          <p className="text-xs text-slate-400 mt-1">
            {scale.source === "user"
              ? `Calibrated from a ${formatLength(scale.reference_distance ?? 0, units)} reference you measured.`
              : scale.source === "detected"
              ? "Derived from the drawing (CAD units or dimension annotations that agree with the wall geometry)."
              : "No usable dimensions were found, so the scale is a guess. Use Scale calibration in the 2D review before relying on sizes."}
          </p>
        </div>

        <div className="p-4 rounded-xl border border-slate-800 bg-[#0e1219]">
          <div className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Dimension annotations read ({dimsWithValues.length})
          </div>
          {dimsWithValues.length > 0 ? (
            <div className="mt-2 flex flex-wrap gap-1.5 max-h-20 overflow-y-auto">
              {dimsWithValues.map((d) => (
                <span
                  key={d.id}
                  className="px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-xs font-mono text-cyan-300"
                  title={`Read as ${d.value_meters} m`}
                >
                  {d.text}
                </span>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-500 mt-2">No dimension text was found on the drawing.</p>
          )}
        </div>
      </div>

      <form onSubmit={handleGenerate} className="rounded-xl border border-slate-800 bg-[#0e1219] p-6 space-y-6" noValidate>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
          <div>
            <label htmlFor="cfg-units" className="block text-xs font-medium text-slate-400 mb-1.5">
              Units
            </label>
            <select
              id="cfg-units"
              value={units}
              onChange={(e) => update({ units: e.target.value as Units })}
              className="w-full px-3 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-sm text-white outline-none focus:border-cyan-500"
            >
              <option value="meters">Metres (m)</option>
              <option value="centimeters">Centimetres (cm)</option>
              <option value="feet">Feet (ft)</option>
            </select>
            <p className="text-[11px] text-slate-500 mt-1">Used for display and input. Models are exported in metres.</p>
          </div>

          <div>
            <label htmlFor="cfg-floors" className="block text-xs font-medium text-slate-400 mb-1.5">
              Number of floors
            </label>
            <input
              id="cfg-floors"
              type="number"
              min={1}
              max={10}
              step={1}
              value={cfg.num_floors}
              onChange={(e) => update({ num_floors: Math.round(Number(e.target.value)) })}
              className="w-full px-3 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-sm text-white font-mono outline-none focus:border-cyan-500"
            />
            {repeated.length > 0 && (
              <p className="text-[11px] text-amber-300/90 mt-1 flex items-start gap-1">
                <Info className="w-3 h-3 mt-0.5 shrink-0" />
                <span>
                  {repeated.length === 1 ? `Floor ${repeated[0]} repeats` : `Floors ${repeated.join(", ")} repeat`} the
                  ground-floor layout. Upload a plan for {repeated.length === 1 ? "it" : "them"} in step 1 to change that.
                </span>
              </p>
            )}
            {unused.length > 0 && (
              <p className="text-[11px] text-amber-300/90 mt-1 flex items-start gap-1">
                <Info className="w-3 h-3 mt-0.5 shrink-0" />
                The plan of floor {unused.join(", ")} is kept but not built.
              </p>
            )}
          </div>

          <div>
            <label htmlFor="cfg-roof" className="block text-xs font-medium text-slate-400 mb-1.5">
              Roof
            </label>
            <select
              id="cfg-roof"
              value={cfg.roof_type}
              onChange={(e) => update({ roof_type: e.target.value as ArchitecturalConfig["roof_type"] })}
              className="w-full px-3 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-sm text-white outline-none focus:border-cyan-500"
            >
              <option value="flat">Flat</option>
              <option value="gable">Gable (two slopes)</option>
              <option value="hip">Hip (slopes on every side)</option>
            </select>
            <p className="text-[11px] text-slate-500 mt-1">
              Generated from the building outline. Lower parts of the house get their own roof, or a terrace where a door leads onto them.
            </p>
          </div>

          {cfg.roof_type !== "flat" && (
            <div>
              <label htmlFor="cfg-pitch" className="block text-xs font-medium text-slate-400 mb-1.5">
                Roof pitch (degrees)
              </label>
              <input
                id="cfg-pitch"
                type="number"
                min={5}
                max={60}
                step={1}
                value={cfg.roof_pitch_deg || ""}
                onChange={(e) => update({ roof_pitch_deg: Number(e.target.value) })}
                className="w-full px-3 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-sm text-white font-mono outline-none focus:border-cyan-500"
              />
            </div>
          )}

          {LENGTH_FIELDS.map((f) => (
            <div key={f.key}>
              <label htmlFor={`cfg-${f.key}`} className="block text-xs font-medium text-slate-400 mb-1.5">
                {f.label} ({suffix})
              </label>
              <UnitInput
                id={`cfg-${f.key}`}
                meters={cfg[f.key]}
                units={units}
                min={f.min}
                max={f.max}
                onChange={(m) => update({ [f.key]: Math.round(m * 10000) / 10000 } as Partial<ArchitecturalConfig>)}
              />
              <p className="text-[11px] text-slate-500 mt-1">{f.hint}</p>
            </div>
          ))}
        </div>

        {cfg.num_floors > 1 && errors.every((e) => !e.startsWith("Number of floors")) && (
          <fieldset className="pt-4 border-t border-slate-800">
            <legend className="sr-only">Wall height of each floor</legend>
            <div className="text-xs font-medium text-slate-300">Wall height of each floor ({suffix})</div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-3">
              {Array.from({ length: cfg.num_floors }, (_, f) => (
                <div key={f}>
                  <label htmlFor={`cfg-storey-${f}`} className="block text-[11px] text-slate-400 mb-1">
                    Floor {f + 1}
                    {cfg.floor_wall_heights?.[String(f)] === undefined && <span className="text-slate-600"> · same as above</span>}
                  </label>
                  <UnitInput
                    id={`cfg-storey-${f}`}
                    meters={storeyWallHeight(cfg, f)}
                    units={units}
                    min={1.8}
                    max={8}
                    onChange={(m) => {
                      const next = { ...cfg.floor_wall_heights };
                      if (Math.abs(m - cfg.wall_height) < 0.0005) delete next[String(f)];
                      else next[String(f)] = Math.round(m * 10000) / 10000;
                      update({ floor_wall_heights: next });
                    }}
                  />
                </div>
              ))}
            </div>
          </fieldset>
        )}

        {errors.length > 0 && (
          <ul role="alert" className="p-3 rounded-lg bg-rose-950/40 border border-rose-900 text-xs text-rose-200 space-y-1">
            {errors.map((err) => (
              <li key={err}>• {err}</li>
            ))}
          </ul>
        )}

        <div className="flex items-center justify-between pt-4 border-t border-slate-800 gap-4">
          <div className="text-xs text-slate-400 flex items-center gap-2">
            {cfg.source === "user" ? (
              <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
            ) : (
              <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
            )}
            <span>
              {cfg.source === "user"
                ? "Vertical dimensions confirmed by you."
                : "Vertical dimensions are typical residential defaults; review them before generating."}
            </span>
          </div>

          <button
            type="submit"
            disabled={loading || errors.length > 0}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg text-sm font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950 transition shadow-lg shadow-cyan-500/20 disabled:opacity-50 shrink-0"
          >
            {loading ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                Generating 3D model…
              </>
            ) : (
              <>
                <Box className="w-4 h-4" />
                Generate 3D model
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </div>
      </form>
    </div>
  );
}
