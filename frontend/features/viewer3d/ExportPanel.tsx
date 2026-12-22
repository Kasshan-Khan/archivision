"use client";

import React, { useState } from "react";
import { Box, Loader2 } from "lucide-react";
import type { ExportFormat, PaperSize } from "@/lib/api";
import type { ModelCustomization, TitleBlock } from "@/types/architecture";

const GROUPS: { title: string; note?: string; items: { fmt: ExportFormat; title: string; desc: string }[] }[] = [
  {
    title: "Drawings",
    items: [
      { fmt: "sheets", title: "Drawing sheets (PDF)", desc: "Plans with dimensions, four elevations and schedules, to scale" },
      { fmt: "pdf", title: "PDF report", desc: "Plan, room schedule, quantities and costs" },
      { fmt: "dxf", title: "DXF drawing", desc: "Layered 2D plan in metres for AutoCAD and other CAD tools" },
    ],
  },
  {
    title: "3D models",
    note: "In metres, with the furniture. Unsaved style changes are saved first.",
    items: [
      { fmt: "ifc", title: "IFC 4 (BIM)", desc: "Walls, openings, slabs, rooms and quantities for Revit, ArchiCAD and other BIM programs" },
      { fmt: "glb", title: "GLB (binary glTF)", desc: "Best for Blender, Unity, Unreal, three.js" },
      { fmt: "gltf", title: "glTF (JSON, embedded buffers)", desc: "Single self-contained text file" },
      { fmt: "obj", title: "OBJ", desc: "Geometry only; widely supported by CAD and 3D tools" },
    ],
  },
  {
    title: "Data",
    items: [
      { fmt: "csv", title: "Quantities (CSV)", desc: "Take-off and room schedule for Excel" },
      { fmt: "preview", title: "2D plan image (PNG)", desc: "The plan image used for recognition" },
    ],
  },
];

const FIELDS: { key: keyof TitleBlock; label: string; max: number; wide?: boolean }[] = [
  { key: "client", label: "Client", max: 80, wide: true },
  { key: "address", label: "Address", max: 120, wide: true },
  { key: "drawn_by", label: "Drawn by", max: 60 },
  { key: "number", label: "Drawing no.", max: 30 },
  { key: "revision", label: "Revision", max: 12 },
];

export default function ExportPanel({
  exporting,
  error,
  customization,
  onChange,
  onExport,
}: {
  exporting: ExportFormat | null;
  error: string | null;
  customization: ModelCustomization;
  onChange: (patch: Partial<ModelCustomization>) => void;
  onExport: (format: ExportFormat, paper?: PaperSize) => void;
}) {
  const [paper, setPaper] = useState<PaperSize>("A3");
  const block = customization.title_block;
  const field = "w-full px-2 py-1.5 rounded bg-slate-950 border border-slate-700 text-white";

  return (
    <div className="space-y-5">
      {error && <p className="p-2 rounded bg-rose-950/40 border border-rose-900 text-rose-200">{error}</p>}
      {GROUPS.map((group) => (
        <section key={group.title} className="space-y-2">
          <h4 className="font-semibold text-slate-300 uppercase tracking-wider text-[11px]">{group.title}</h4>
          {group.note && <p className="text-slate-500">{group.note}</p>}
          {group.items.map((item) => (
            <div key={item.fmt} className="rounded-xl bg-[#131822] border border-slate-800">
              <button
                onClick={() => onExport(item.fmt, item.fmt === "sheets" ? paper : undefined)}
                disabled={exporting !== null}
                className="w-full text-left p-3 rounded-xl border border-transparent hover:bg-[#192130] hover:border-cyan-500/60 transition disabled:opacity-60"
              >
                <span className="font-semibold text-white flex items-center justify-between">
                  {item.title}
                  {exporting === item.fmt ? (
                    <Loader2 className="w-4 h-4 text-cyan-400 animate-spin" />
                  ) : (
                    <Box className="w-4 h-4 text-cyan-400" />
                  )}
                </span>
                <span className="block text-[11px] text-slate-400 mt-0.5">{item.desc}</span>
              </button>
              {item.fmt === "sheets" && (
                <details className="px-3 pb-3 text-slate-400">
                  <summary className="cursor-pointer hover:text-white">Paper {paper} and title block</summary>
                  <div className="grid grid-cols-2 gap-2 mt-2">
                    <label className="col-span-2">
                      <span className="block mb-1">Paper size</span>
                      <select value={paper} onChange={(e) => setPaper(e.target.value as PaperSize)} className={field}>
                        <option value="A4">A4, 297 × 210 mm</option>
                        <option value="A3">A3, 420 × 297 mm</option>
                        <option value="A2">A2, 594 × 420 mm</option>
                        <option value="A1">A1, 841 × 594 mm</option>
                      </select>
                    </label>
                    {FIELDS.map((f) => (
                      <label key={f.key} className={f.wide ? "col-span-2" : undefined}>
                        <span className="block mb-1">{f.label}</span>
                        <input
                          value={block[f.key]}
                          maxLength={f.max}
                          onChange={(e) =>
                            onChange({
                              title_block: { ...block, [f.key]: e.target.value },
                            })
                          }
                          className={field}
                        />
                      </label>
                    ))}
                  </div>
                  <p className="mt-2 text-[10px] text-slate-500">
                    The largest standard scale that fits is chosen. Print at 100 % (actual size) to keep it. Client details never
                    appear in the read-only link.
                  </p>
                </details>
              )}
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
