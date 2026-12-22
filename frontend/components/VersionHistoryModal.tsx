"use client";

import React, { useEffect, useState } from "react";
import { History, Loader2, X } from "lucide-react";
import { api } from "@/lib/api";
import type { PlanVersion } from "@/types/architecture";

export default function VersionHistoryModal({
  projectId,
  restoring,
  onRestore,
  onClose,
}: {
  projectId: string;
  restoring: boolean;
  onRestore: (versionId: string) => void;
  onClose: () => void;
}) {
  const [versions, setVersions] = useState<PlanVersion[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    api
      .listVersions(projectId)
      .then((v) => active && setVersions(v))
      .catch((err) => active && setError(err instanceof Error ? err.message : "Could not load earlier versions"));
    return () => {
      active = false;
    };
  }, [projectId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-6" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="versions-title"
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-lg max-h-[80vh] flex flex-col rounded-xl border border-slate-700 bg-[#0d1118] shadow-2xl"
      >
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between">
          <h3 id="versions-title" className="text-sm font-semibold text-white flex items-center gap-2">
            <History className="w-4 h-4 text-cyan-400" />
            Earlier versions of this plan
          </h3>
          <button onClick={onClose} aria-label="Close" className="text-slate-400 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-5 overflow-y-auto space-y-2 text-xs">
          {error && <p className="p-2 rounded bg-rose-950/40 border border-rose-900 text-rose-200">{error}</p>}
          {!versions && !error && (
            <p className="flex items-center gap-2 text-slate-400">
              <Loader2 className="w-3.5 h-3.5 animate-spin" /> Loading…
            </p>
          )}
          {versions?.length === 0 && (
            <p className="text-slate-400">
              Nothing here yet. A version is kept each time you save a change, recalibrate or analyse the plan again.
            </p>
          )}
          {versions?.map((v) => (
            <div key={v.id} className="p-3 rounded-lg bg-[#131822] border border-slate-800 flex items-center justify-between gap-3">
              <div>
                <div className="text-white font-medium">{v.label}</div>
                <div className="text-slate-400 mt-0.5">
                  {new Date(v.created_at).toLocaleString()} · {v.walls} walls · {v.rooms} rooms · {v.openings} openings
                </div>
              </div>
              <button
                onClick={() => onRestore(v.id)}
                disabled={restoring}
                className="px-3 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700 disabled:opacity-50"
              >
                Restore
              </button>
            </div>
          ))}
        </div>
        <p className="px-5 py-3 border-t border-slate-800 text-[11px] text-slate-500">
          Restoring keeps your current plan as a version too. The latest 30 are kept.
        </p>
      </div>
    </div>
  );
}
