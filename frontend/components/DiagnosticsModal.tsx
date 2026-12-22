"use client";

import React, { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Loader2,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import type { DiagnosticReport } from "@/types/architecture";

export default function DiagnosticsModal({
  projectId,
  floor = 0,
  onClose,
}: {
  projectId: string;
  /** Floor whose drawing is shown. The validation report covers the whole building. */
  floor?: number;
  onClose: () => void;
}) {
  const [report, setReport] = useState<DiagnosticReport | null>(null);
  const [activeKey, setActiveKey] = useState<string>("original");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .getDiagnostics(projectId, floor)
      .then((res) => {
        setReport(res);
        if (res.stages.length > 0) {
          setActiveKey(res.stages[res.stages.length - 1].key);
        }
      })
      .finally(() => setLoading(false));
  }, [projectId, floor]);

  const activeStage = report?.stages.find((s) => s.key === activeKey);

  return (
    <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="w-full max-w-6xl h-[88vh] rounded-2xl border border-slate-700 bg-[#0d1118] flex flex-col overflow-hidden shadow-2xl">
        <div className="h-14 px-5 border-b border-slate-800 flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2.5">
            <Activity className="w-4 h-4 text-cyan-400" />
            <h2 className="text-sm font-semibold text-white">
              CV Pipeline Diagnostics & Geometric Validation{floor > 0 ? ` · Floor ${floor + 1}` : ""}
            </h2>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {loading ? (
          <div className="flex-1 flex items-center justify-center gap-2 text-slate-400 text-sm">
            <Loader2 className="w-5 h-5 animate-spin text-cyan-400" />
            Loading diagnostics...
          </div>
        ) : !report ? (
          <div className="flex-1 flex items-center justify-center text-slate-400 text-sm">
            No diagnostic data available. Run analysis first.
          </div>
        ) : (
          <div className="flex-1 flex overflow-hidden">
            {/* Stage Selector & Validation Report */}
            <aside className="w-84 border-r border-slate-800 p-4 overflow-y-auto space-y-5 text-xs shrink-0">
              <div>
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-2">
                  Pipeline Inspection Stages
                </h3>
                <div className="space-y-1.5">
                  {report.stages.map((st) => (
                    <button
                      key={st.key}
                      onClick={() => setActiveKey(st.key)}
                      className={`w-full text-left px-3 py-2 rounded-lg border transition ${
                        activeKey === st.key
                          ? "bg-cyan-500/20 border-cyan-500 text-cyan-200 font-medium"
                          : "bg-[#131822] border-slate-800 text-slate-300 hover:border-slate-700"
                      }`}
                    >
                      {st.label}
                    </button>
                  ))}
                </div>
              </div>

              {report.validation && (
                <div className="space-y-3 pt-3 border-t border-slate-800">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Geometric Validation
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium ${
                        report.validation.valid
                          ? "bg-emerald-950 text-emerald-300 border border-emerald-700"
                          : "bg-rose-950 text-rose-300 border border-rose-700"
                      }`}
                    >
                      {report.validation.valid ? (
                        <CheckCircle2 className="w-3 h-3" />
                      ) : (
                        <AlertTriangle className="w-3 h-3" />
                      )}
                      {report.validation.valid ? "Valid" : "Errors Found"}
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-1.5">
                    {Object.entries(report.validation.metrics).map(([k, v]) => (
                      <div
                        key={k}
                        className="px-2.5 py-1.5 rounded bg-[#131822] border border-slate-800 flex justify-between"
                      >
                        <span className="text-slate-400 truncate mr-1">
                          {k.replace(/_/g, " ")}
                        </span>
                        <span className="font-mono text-white font-semibold">
                          {v}
                        </span>
                      </div>
                    ))}
                  </div>

                  {report.validation.issues.length > 0 && (
                    <div className="space-y-1.5">
                      {report.validation.issues.map((iss, idx) => (
                        <div
                          key={idx}
                          className={`p-2.5 rounded-lg border text-[11px] ${
                            iss.severity === "error"
                              ? "bg-rose-950/50 border-rose-800 text-rose-200"
                              : "bg-amber-950/40 border-amber-800 text-amber-200"
                          }`}
                        >
                          {iss.message}
                        </div>
                      ))}
                    </div>
                  )}

                  {report.validation.logs && report.validation.logs.length > 0 && (
                    <div className="pt-2">
                      <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                        Processing Logs
                      </div>
                      <div className="p-2.5 rounded-lg bg-[#080a0f] border border-slate-800 font-mono text-[10px] text-slate-400 space-y-1 max-h-40 overflow-y-auto">
                        {report.validation.logs.map((line, i) => (
                          <div key={i}>{line}</div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </aside>

            {/* Stage Preview Canvas */}
            <div className="flex-1 bg-[#07090d] flex items-center justify-center p-6 overflow-auto">
              {activeStage ? (
                <img
                  src={`${api.previewUrl(activeStage.url)}&t=${Date.now()}`}
                  alt={activeStage.label}
                  className="max-w-full max-h-full object-contain rounded-lg border border-slate-800 bg-white"
                />
              ) : (
                <span className="text-slate-500 text-sm">
                  Select a diagnostic stage on the left
                </span>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
