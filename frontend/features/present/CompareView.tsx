"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Link2, Link2Off, Loader2 } from "lucide-react";
import ModelToolbar from "@/features/present/ModelToolbar";
import HouseScene from "@/features/viewer3d/HouseScene";
import { api } from "@/lib/api";
import { CameraLink } from "@/lib/cameraLink";
import { formatArea } from "@/lib/units";
import { DEFAULT_VIEW, type View3DSettings } from "@/stores/useProjectStore";
import type { DesignModel, DesignOption, PlanVersion } from "@/types/architecture";

type Figure = { label: string; value: (d: DesignModel) => number | null; show: (v: number, d: DesignModel) => string };

const quantity = (d: DesignModel, key: string) => d.quantities.items.find((i) => i.key === key)?.quantity ?? 0;
const count = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 0 });
const area = (v: number, d: DesignModel) => formatArea(v, d.units);

const FIGURES: Figure[] = [
  { label: "Floor area", value: (d) => d.quantities.total_floor_area_sqm, show: area },
  { label: "Footprint", value: (d) => d.quantities.footprint_area_sqm, show: area },
  { label: "Floors", value: (d) => d.floors, show: count },
  { label: "Rooms", value: (d) => d.rooms.length, show: count },
  { label: "Bedrooms", value: (d) => d.rooms.filter((r) => r.room_type === "bedroom").length, show: count },
  { label: "Bathrooms", value: (d) => d.rooms.filter((r) => r.room_type === "bathroom").length, show: count },
  { label: "Outside walls", value: (d) => quantity(d, "exterior_finish"), show: area },
  { label: "Roofing", value: (d) => quantity(d, "roofing"), show: area },
  { label: "Doors", value: (d) => quantity(d, "doors") + quantity(d, "garage_doors"), show: count },
  { label: "Windows", value: (d) => quantity(d, "windows"), show: count },
  { label: "Cost of priced items", value: (d) => d.quantities.total_cost, show: (v, d) => `${count(v)} ${d.quantities.currency}` },
];

export default function CompareView({ projectId }: { projectId: string }) {
  const [name, setName] = useState("");
  const [options, setOptions] = useState<DesignOption[] | null>(null);
  const [versions, setVersions] = useState<PlanVersion[]>([]);
  const [picked, setPicked] = useState<[string, string]>(["current", ""]);
  const [designs, setDesigns] = useState<Record<string, DesignModel>>({});
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View3DSettings>({ ...DEFAULT_VIEW, backdrop: "sky", showRoof: true });
  const [linked, setLinked] = useState(true);
  const link = useMemo(() => new CameraLink(), []);
  const change = useCallback((patch: Partial<View3DSettings>) => setView((v) => ({ ...v, ...patch })), []);

  useEffect(() => {
    let active = true;
    Promise.all([api.getProject(projectId), api.listOptions(projectId), api.listVersions(projectId)])
      .then(([p, o, v]) => {
        if (!active) return;
        setName(p.name);
        setOptions(o);
        setVersions(v);
        // Start with the newest option next to the current design
        setPicked((now) => [now[0], now[1] || o[o.length - 1]?.id || v[0]?.id || ""]);
      })
      .catch((err) => active && setError(err instanceof Error ? err.message : "Could not load the designs"));
    return () => {
      active = false;
    };
  }, [projectId]);

  useEffect(() => {
    let active = true;
    for (const id of new Set(picked)) {
      if (!id || designs[id]) continue;
      api
        .getDesign(projectId, id)
        .then((d) => active && setDesigns((all) => ({ ...all, [id]: d })))
        .catch((err) => active && setError(err instanceof Error ? err.message : "Could not load that design"));
    }
    return () => {
      active = false;
    };
  }, [projectId, picked, designs]);

  const [left, right] = picked.map((id) => designs[id]);
  const choice = (side: 0 | 1) => (
    <select
      aria-label={side === 0 ? "Design on the left" : "Design on the right"}
      value={picked[side]}
      onChange={(e) => {
        setError(null);
        setPicked((p) => (side === 0 ? [e.target.value, p[1]] : [p[0], e.target.value]));
      }}
      className="w-full px-2.5 py-2 rounded-lg bg-[#090c11] border border-slate-700 text-xs text-white"
    >
      {!picked[side] && <option value="">Choose a design</option>}
      <option value="current">Current design</option>
      {options && options.length > 0 && (
        <optgroup label="Options">
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {o.name}
            </option>
          ))}
        </optgroup>
      )}
      {versions.length > 0 && (
        <optgroup label="Earlier plan versions (current colours)">
          {versions.map((v) => (
            <option key={v.id} value={v.id}>
              {new Date(v.created_at).toLocaleString()}, {v.label.toLowerCase()}
            </option>
          ))}
        </optgroup>
      )}
    </select>
  );

  const scene = left?.scene ?? right?.scene;
  const floors = Math.max(left?.floors ?? 1, right?.floors ?? 1);

  return (
    <main className="h-dvh flex flex-col bg-[#090c11] text-slate-300 text-xs">
      <header className="flex flex-wrap items-center gap-3 px-4 py-3 border-b border-slate-800">
        <Link href={`/project/${projectId}`} aria-label="Back to the project" className="p-1.5 rounded-lg text-slate-400 hover:text-white">
          <ArrowLeft className="w-4 h-4" />
        </Link>
        <h1 className="text-sm font-semibold text-white mr-auto">Compare designs{name && ` · ${name}`}</h1>
        {scene && (
          <ModelToolbar scene={{ ...scene, num_floors: floors }} view={view} onChange={change} walking={false}>
            <button
              aria-pressed={linked}
              onClick={() => setLinked((l) => !l)}
              className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg font-medium ${
                linked ? "bg-cyan-500 text-slate-950" : "bg-[#0d1118]/90 border border-slate-700/80 text-slate-200"
              }`}
            >
              {linked ? <Link2 className="w-3.5 h-3.5" /> : <Link2Off className="w-3.5 h-3.5" />}
              Move together
            </button>
          </ModelToolbar>
        )}
      </header>
      {error && <p className="m-3 p-2 rounded bg-rose-950/40 border border-rose-900 text-rose-200">{error}</p>}
      {options?.length === 0 && versions.length === 0 && (
        <p className="m-3 p-2.5 rounded bg-amber-950/40 border border-amber-800 text-amber-200">
          There is only one design so far. Keep it as an option under Present in the 3D view, change the design, then come back.
        </p>
      )}

      <div className="flex-1 min-h-0 grid grid-cols-1 md:grid-cols-2 grid-rows-2 md:grid-rows-1 gap-px bg-slate-800">
        {([0, 1] as const).map((side) => {
          const d = side === 0 ? left : right;
          return (
            <section key={side} className="relative min-h-0 bg-[#090d14] flex flex-col">
              <div className="p-2 bg-[#0d1118]">{choice(side)}</div>
              <div className="flex-1 min-h-0 relative">
                {d ? (
                  <HouseScene
                    key={d.id}
                    scene={d.scene}
                    customization={d.customization}
                    units={d.units}
                    view3d={view.visibleFloor !== "all" && view.visibleFloor >= d.floors ? { ...view, visibleFloor: "all" } : view}
                    cameraLink={linked ? link : undefined}
                    linkId={String(side)}
                  />
                ) : picked[side] && !error ? (
                  <div className="absolute inset-0 flex items-center justify-center gap-2 text-slate-400">
                    <Loader2 className="w-4 h-4 animate-spin text-cyan-400" /> Building the model…
                  </div>
                ) : null}
              </div>
            </section>
          );
        })}
      </div>

      {left && right && (
        <div className="max-h-[34vh] overflow-auto border-t border-slate-800">
          <table className="w-full tabular-nums">
            <thead className="sticky top-0 bg-[#0d1118] text-slate-400">
              <tr>
                <th className="text-left font-medium px-4 py-2">Figure</th>
                <th className="text-right font-medium px-4 py-2">{left.name}</th>
                <th className="text-right font-medium px-4 py-2">{right.name}</th>
                <th className="text-right font-medium px-4 py-2">Difference</th>
              </tr>
            </thead>
            <tbody>
              {FIGURES.map((f) => {
                const [a, b] = [f.value(left), f.value(right)];
                if (a === null && b === null) return null;
                const diff = a !== null && b !== null ? b - a : null;
                const same = diff !== null && Math.abs(diff) < 0.005;
                return (
                  <tr key={f.label} className="border-t border-slate-800/70">
                    <td className="px-4 py-1.5 text-slate-400">{f.label}</td>
                    <td className="px-4 py-1.5 text-right text-white">{a === null ? "no rates" : f.show(a, left)}</td>
                    <td className="px-4 py-1.5 text-right text-white">{b === null ? "no rates" : f.show(b, right)}</td>
                    <td className={`px-4 py-1.5 text-right ${same || diff === null ? "text-slate-600" : "text-cyan-300 font-medium"}`}>
                      {diff === null ? "" : same ? "same" : `${diff > 0 ? "+" : "−"}${f.show(Math.abs(diff), right)}`}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
