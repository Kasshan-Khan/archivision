"use client";

import React, { useEffect, useState } from "react";
import { ChevronDown, CircleAlert, CircleCheck, Loader2, RotateCcw } from "lucide-react";
import { api } from "@/lib/api";
import { areaSuffix, fromDisplay, toDisplay, unitSuffix } from "@/lib/units";
import type { CheckResult, ChecksReport, ModelCustomization, Units } from "@/types/architecture";

const SQFT = 10.7639104;

/** Between the unit a check is stored in and the unit the project shows. */
function shown(value: number, unit: string, units: Units): number {
  if (unit === "m") return toDisplay(value, units);
  if (unit === "m²" && units === "feet") return Number((value * SQFT).toFixed(1));
  return Number(value.toFixed(unit === "%" ? 1 : 2));
}

function stored(value: number, unit: string, units: Units): number {
  if (unit === "m") return fromDisplay(value, units);
  return unit === "m²" && units === "feet" ? value / SQFT : value;
}

const suffix = (unit: string, units: Units) => (unit === "m" ? unitSuffix(units) : unit === "m²" ? areaSuffix(units) : unit);

export default function ChecksPanel({
  projectId,
  units,
  customization,
  onChange,
  onShowRoom,
}: {
  projectId: string;
  units: Units;
  customization: ModelCustomization;
  onChange: (patch: Partial<ModelCustomization>) => void;
  onShowRoom: (roomId: string) => void;
}) {
  const [report, setReport] = useState<ChecksReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showLimits, setShowLimits] = useState(false);
  const [showPassed, setShowPassed] = useState(false);

  useEffect(() => {
    let active = true;
    api
      .getChecks(projectId)
      .then((r) => active && setReport(r))
      .catch((err) => active && setError(err instanceof Error ? err.message : "Could not check the design"));
    return () => {
      active = false;
    };
  }, [projectId]);

  if (error) return <p className="p-2 rounded bg-rose-950/40 border border-rose-900 text-rose-200">{error}</p>;
  if (!report)
    return (
      <p className="flex items-center gap-2 text-slate-400">
        <Loader2 className="w-3.5 h-3.5 animate-spin" /> Checking the design…
      </p>
    );

  const own = customization.check_limits ?? {};
  const limitOf = (key: string) => own[key] ?? report.limits.find((l) => l.key === key)?.default ?? 0;
  // The measured values do not depend on the limits, so a changed limit shows at once
  const passes = (r: CheckResult) =>
    r.key === null || r.value === null
      ? r.ok
      : r.kind === "min"
        ? r.value >= limitOf(r.key) - 0.005
        : r.value <= limitOf(r.key) + 0.0005;
  const failed = report.results.filter((r) => !passes(r));
  const passed = report.results.filter(passes);
  const floors = new Set(report.results.map((r) => r.floor)).size > 1;

  const setLimit = (key: string, unit: string, text: string) => {
    const next = { ...own };
    const v = Number(text);
    if (text.trim() === "" || !Number.isFinite(v) || v < 0) delete next[key];
    else next[key] = stored(v, unit, units);
    onChange({ check_limits: next });
  };

  const row = (r: CheckResult, n: number, ok: boolean) => (
    <li key={`${r.key}-${r.subject}-${r.floor}-${n}`}>
      <button
        disabled={!r.room_id}
        onClick={() => r.room_id && onShowRoom(r.room_id)}
        title={r.room_id ? "Show this room in the model" : undefined}
        className={`w-full text-left p-2.5 rounded-lg bg-[#131822] border ${ok ? "border-slate-800" : "border-amber-700/60"} ${
          r.room_id ? "hover:border-cyan-500/60" : "cursor-default"
        }`}
      >
        <span className="flex justify-between gap-2">
          <span className="text-white font-medium">
            {r.subject}
            {floors && <span className="text-slate-500 font-normal"> · floor {r.floor + 1}</span>}
          </span>
          {r.value !== null && (
            <span className={`font-mono whitespace-nowrap ${ok ? "text-slate-300" : "text-amber-300"}`}>
              {shown(r.value, r.unit, units)} {suffix(r.unit, units)}
            </span>
          )}
        </span>
        <span className="block mt-0.5 text-[11px] text-slate-400">
          {r.label}
          {r.key && `, ${r.kind === "min" ? "at least" : "at most"} ${shown(limitOf(r.key), r.unit, units)} ${suffix(r.unit, units)}`}
          {r.note && `. ${r.note}`}
        </span>
      </button>
    </li>
  );

  return (
    <div className="space-y-4">
      <p className="p-2.5 rounded bg-[#131822] border border-slate-800 text-slate-400 leading-relaxed">
        Guidance only. The limits are common starting values for houses, not the rules of your area. Set them to your local
        building code, and have the design checked by a professional before building.
      </p>
      {report.notes.map((n) => (
        <p key={n} className="p-2 rounded bg-amber-950/40 border border-amber-800 text-amber-200">
          {n}
        </p>
      ))}

      <section className="space-y-2">
        <h4 className="flex items-center gap-1.5 font-semibold text-white">
          {failed.length ? <CircleAlert className="w-4 h-4 text-amber-400" /> : <CircleCheck className="w-4 h-4 text-emerald-400" />}
          {failed.length ? `${failed.length} to look at` : "Everything is within the limits"}
        </h4>
        <ul className="space-y-1.5">{failed.map((r, n) => row(r, n, false))}</ul>
      </section>

      <section className="space-y-2">
        <button
          onClick={() => setShowPassed((s) => !s)}
          aria-expanded={showPassed}
          className="w-full flex items-center justify-between font-semibold text-slate-300 hover:text-white"
        >
          {passed.length} within the limits
          <ChevronDown className={`w-4 h-4 transition ${showPassed ? "rotate-180" : ""}`} />
        </button>
        {showPassed && <ul className="space-y-1.5">{passed.map((r, n) => row(r, n, true))}</ul>}
      </section>

      <section className="space-y-2">
        <button
          onClick={() => setShowLimits((s) => !s)}
          aria-expanded={showLimits}
          className="w-full flex items-center justify-between font-semibold text-slate-300 hover:text-white"
        >
          Change the limits
          <ChevronDown className={`w-4 h-4 transition ${showLimits ? "rotate-180" : ""}`} />
        </button>
        {showLimits && (
          <div className="space-y-1.5">
            {report.limits.map((l) => (
              <label key={l.key} className="flex items-center justify-between gap-2">
                <span className="text-slate-400">
                  {l.label} <span className="text-slate-600">({l.kind === "min" ? "at least" : "at most"})</span>
                </span>
                <span className="flex items-center gap-1.5 shrink-0">
                  <input
                    key={`${l.key}-${own[l.key] === undefined}`}
                    type="number"
                    min={0}
                    step="any"
                    placeholder={String(shown(l.default, l.unit, units))}
                    defaultValue={own[l.key] === undefined ? "" : shown(own[l.key], l.unit, units)}
                    onBlur={(e) => setLimit(l.key, l.unit, e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                    className="w-20 px-1.5 py-1 rounded bg-slate-950 border border-slate-700 text-white font-mono text-right"
                  />
                  <span className="w-6 text-slate-500">{suffix(l.unit, units)}</span>
                </span>
              </label>
            ))}
            {Object.keys(own).length > 0 && (
              <button
                onClick={() => onChange({ check_limits: {} })}
                className="inline-flex items-center gap-1.5 text-slate-400 hover:text-white"
              >
                <RotateCcw className="w-3 h-3" /> Use the starting values again
              </button>
            )}
          </div>
        )}
      </section>
      <p className="text-[10px] text-slate-500">
        Not checked: structure, headroom above stairs, escape routes, fire protection, insulation, plot limits.
      </p>
    </div>
  );
}
