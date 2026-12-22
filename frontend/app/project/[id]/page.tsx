"use client";

import React, { useEffect } from "react";
import { useParams, useRouter } from "next/navigation";
import dynamic from "next/dynamic";
import {
  AlertTriangle,
  ArrowLeft,
  Box,
  Building2,
  Check,
  Loader2,
  PenTool,
  Sliders,
  Upload,
  X,
} from "lucide-react";
import ConfigStage from "@/features/configure/ConfigStage";
import FloorPlanEditorStage from "@/features/editor2d/FloorPlanEditorStage";
import UploadStage from "@/features/upload/UploadStage";
import { BUSY_STATUSES, useProjectStore, type WorkflowStage } from "@/stores/useProjectStore";

// Three.js / R3F only runs in the browser
const Workspace3DStage = dynamic(() => import("@/features/viewer3d/Workspace3DStage"), {
  ssr: false,
  loading: () => (
    <div className="h-full flex items-center justify-center text-slate-400 text-sm gap-2">
      <Loader2 className="w-5 h-5 animate-spin text-cyan-400" />
      Initializing 3D viewport…
    </div>
  ),
});

const STAGES: { id: WorkflowStage; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: "upload", label: "Upload", icon: Upload },
  { id: "analyze", label: "Review 2D", icon: PenTool },
  { id: "configure", label: "Configure", icon: Sliders },
  { id: "view3d", label: "3D & Export", icon: Box },
];

export default function ProjectWorkspacePage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const {
    project,
    iar,
    scene,
    activeStage,
    setStage,
    loadProject,
    waitWhileBusy,
    loading,
    error,
    setError,
  } = useProjectStore();

  const projectId = params?.id;
  const busy = project ? BUSY_STATUSES.includes(project.status) : false;

  useEffect(() => {
    if (projectId) loadProject(projectId);
  }, [projectId, loadProject]);

  // A project can be opened while the server is still processing it (e.g. a sample
  // that was just loaded). Poll until it settles, then reload the results.
  useEffect(() => {
    if (!projectId || !project || project.id !== projectId) return;
    if (!BUSY_STATUSES.includes(project.status)) return;
    let cancelled = false;
    (async () => {
      await waitWhileBusy(projectId);
      if (!cancelled) await loadProject(projectId);
    })();
    return () => {
      cancelled = true;
    };
    // Only re-run when the project identity or busy state changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, project?.id, busy]);

  const isDisabled = (id: WorkflowStage) =>
    busy ||
    ((id === "analyze" || id === "configure") && !iar) ||
    (id === "view3d" && !scene);

  const isDone = (id: WorkflowStage) =>
    (id === "upload" && Boolean(project?.source_filename)) ||
    ((id === "analyze" || id === "configure") && Boolean(iar)) ||
    (id === "view3d" && Boolean(scene));

  return (
    <div className="h-screen bg-[#090b0f] text-slate-100 flex flex-col overflow-hidden">
      <header className="h-14 border-b border-slate-800/90 bg-[#0d1017] px-4 flex items-center justify-between shrink-0 gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => router.push("/")}
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
            title="Back to dashboard"
            aria-label="Back to dashboard"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <Building2 className="w-4 h-4 text-cyan-400 shrink-0" />
          <span className="text-sm font-semibold text-white truncate">
            {project?.name || "Loading project…"}
          </span>
        </div>

        <nav className="flex items-center gap-1" aria-label="Workflow">
          {STAGES.map((st, idx) => {
            const Icon = st.icon;
            const isActive = activeStage === st.id;
            const disabled = isDisabled(st.id);
            return (
              <React.Fragment key={st.id}>
                {idx > 0 && <span className="w-4 h-px bg-slate-700" aria-hidden />}
                <button
                  disabled={disabled}
                  onClick={() => setStage(st.id)}
                  aria-current={isActive ? "step" : undefined}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                    isActive
                      ? "bg-cyan-500 text-slate-950 font-semibold"
                      : disabled
                      ? "text-slate-600 cursor-not-allowed"
                      : "text-slate-300 hover:text-white hover:bg-slate-800"
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  <span className="hidden sm:inline">
                    {idx + 1}. {st.label}
                  </span>
                  {!isActive && isDone(st.id) && <Check className="w-3 h-3 text-emerald-400" />}
                </button>
              </React.Fragment>
            );
          })}
        </nav>

        <div className="text-xs text-slate-400 font-mono hidden lg:block truncate max-w-[16rem]">
          {project?.source_filename || "No file"}
        </div>
      </header>

      {error && (
        <div
          role="alert"
          className="bg-rose-950/60 border-b border-rose-800 px-6 py-2 text-xs text-rose-200 flex items-center justify-between gap-4"
        >
          <span className="flex items-center gap-2">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
            {error}
          </span>
          <button onClick={() => setError(null)} className="text-rose-300 hover:text-white" aria-label="Dismiss">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {busy && project && (
        <div className="border-b border-cyan-900/60 bg-cyan-950/30 px-6 py-2.5">
          <div className="flex items-center justify-between text-xs text-cyan-200 max-w-5xl mx-auto gap-4">
            <span className="flex items-center gap-2">
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
              {project.status_message}
            </span>
            <span className="font-mono">{project.progress}%</span>
          </div>
          <div className="h-1 mt-2 rounded-full bg-slate-800 overflow-hidden max-w-5xl mx-auto">
            <div
              className="h-full bg-cyan-400 transition-all duration-500"
              style={{ width: `${Math.max(5, project.progress)}%` }}
            />
          </div>
        </div>
      )}

      <main className="flex-1 min-h-0 overflow-auto">
        {loading && !project ? (
          <div className="h-[70vh] flex items-center justify-center gap-2 text-slate-400 text-sm">
            <Loader2 className="w-5 h-5 animate-spin text-cyan-400" />
            Loading project…
          </div>
        ) : !project ? (
          <div className="h-[70vh] flex flex-col items-center justify-center gap-3 text-slate-400 text-sm">
            <p>This project could not be loaded.</p>
            <button onClick={() => router.push("/")} className="text-cyan-400 hover:underline">
              Back to dashboard
            </button>
          </div>
        ) : activeStage === "upload" ? (
          <UploadStage />
        ) : activeStage === "analyze" ? (
          <FloorPlanEditorStage />
        ) : activeStage === "configure" ? (
          <ConfigStage />
        ) : (
          <Workspace3DStage />
        )}
      </main>
    </div>
  );
}
