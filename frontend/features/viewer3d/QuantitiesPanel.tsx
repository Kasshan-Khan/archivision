"use client";

import React, { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import type { ModelCustomization, QuantitiesReport } from "@/types/architecture";

const number = (v: number, digits = 2) =>
  v.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });

export default function QuantitiesPanel({
  projectId,
  customization,
  onChange,
}: {
  projectId: string;
  customization: ModelCustomization;
  onChange: (patch: Partial<ModelCustomization>) => void;
}) {
  const [report, setReport] = useState<QuantitiesReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    api
      .getQuantities(projectId)
      .then((q) => active && setReport(q))
      .catch((err) => active && setError(err instanceof Error ? err.message : "Could not calculate quantities"));
    return () => {
      active = false;
    };
  }, [projectId]);

  if (error) return <p className="p-2 rounded bg-rose-950/40 border border-rose-900 text-rose-200">{error}</p>;
  if (!report)
    return (
      <p className="flex items-center gap-2 text-slate-400">
        <Loader2 className="w-3.5 h-3.5 animate-spin" /> Measuring the model…
      </p>
    );

  const rates = customization.cost_rates ?? {};
  const currency = customization.currency ?? "USD";
  const priced = report.items.filter((i) => rates[i.key] > 0);
  const total = priced.reduce((sum, i) => sum + i.quantity * rates[i.key], 0);

  const setRate = (key: string, text: string) => {
    const next = { ...rates };
    const v = Number(text);
    if (text.trim() === "" || !Number.isFinite(v) || v <= 0) delete next[key];
    else next[key] = v;
    onChange({ cost_rates: next });
  };

  return (
    <div className="space-y-4">
      {report.scale_source === "estimated" && (
        <p className="p-2 rounded bg-amber-950/40 border border-amber-800 text-amber-200">
          The drawing scale is estimated, so these quantities are approximate until you calibrate it in the 2D review.
        </p>
      )}
      <div className="grid grid-cols-2 gap-2">
        <div className="p-2.5 rounded-lg bg-[#131822] border border-slate-800">
          <div className="text-slate-400">Net floor area</div>
          <div className="text-white font-mono text-sm">{number(report.total_floor_area_sqm, 1)} m²</div>
        </div>
        <div className="p-2.5 rounded-lg bg-[#131822] border border-slate-800">
          <div className="text-slate-400">Footprint</div>
          <div className="text-white font-mono text-sm">{number(report.footprint_area_sqm, 1)} m²</div>
        </div>
      </div>

      <label className="flex items-center justify-between gap-3">
        <span className="text-slate-400">Currency for your rates</span>
        <input
          value={currency}
          maxLength={8}
          onChange={(e) => onChange({ currency: e.target.value })}
          className="w-20 px-2 py-1 rounded bg-slate-950 border border-slate-700 text-white font-mono text-right"
        />
      </label>

      <table className="w-full">
        <thead>
          <tr className="text-[11px] text-slate-400 text-left border-b border-slate-800">
            <th className="font-medium pb-1.5">Item</th>
            <th className="font-medium pb-1.5 text-right">Quantity</th>
            <th className="font-medium pb-1.5 text-right">Rate / unit</th>
          </tr>
        </thead>
        <tbody>
          {report.items.map((i) => (
            <tr key={i.key} className="border-b border-slate-800/70">
              <td className="py-1.5 pr-2 text-slate-200">{i.label}</td>
              <td className="py-1.5 text-right font-mono text-white whitespace-nowrap">
                {number(i.quantity, i.unit === "pcs" ? 0 : 2)} <span className="text-slate-500">{i.unit}</span>
              </td>
              <td className="py-1.5 pl-2 text-right">
                <input
                  type="number"
                  min={0}
                  step="any"
                  placeholder="–"
                  aria-label={`Rate per ${i.unit} for ${i.label}`}
                  defaultValue={rates[i.key] ?? ""}
                  onChange={(e) => setRate(i.key, e.target.value)}
                  className="w-20 px-1.5 py-1 rounded bg-slate-950 border border-slate-700 text-white font-mono text-right"
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {priced.length > 0 ? (
        <div className="p-3 rounded-lg bg-cyan-950/30 border border-cyan-500/40 flex justify-between items-baseline">
          <span className="text-slate-300">
            Total, {priced.length} of {report.items.length} items priced
          </span>
          <span className="text-white font-mono text-sm">
            {number(total)} {currency}
          </span>
        </div>
      ) : (
        <p className="text-slate-500">Enter your own unit rates to get a cost estimate. No prices are assumed.</p>
      )}
      <p className="text-[10px] text-slate-500">
        Areas are net of wall thickness and openings. Export as CSV or in the PDF report from the Export tab.
      </p>
    </div>
  );
}
