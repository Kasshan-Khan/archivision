"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Box,
  Building2,
  CheckCircle2,
  Clock,
  Edit3,
  FileCode2,
  FileImage,
  FileText,
  FolderPlus,
  Layers,
  Loader2,
  Plus,
  Sparkles,
  Trash2,
  Upload,
  AlertCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import type { ProjectMetadata, SamplePlanInfo } from "@/types/architecture";

const STATUS_STYLE: Record<string, { label: string; cls: string }> = {
  created: { label: "Draft", cls: "bg-slate-800 text-slate-300 border-slate-700" },
  uploaded: { label: "Uploaded", cls: "bg-sky-950/70 text-sky-300 border-sky-800" },
  analyzing: { label: "Analyzing", cls: "bg-amber-950/70 text-amber-300 border-amber-800" },
  analyzed: { label: "2D Ready", cls: "bg-indigo-950/70 text-indigo-300 border-indigo-800" },
  generating_3d: { label: "Building 3D", cls: "bg-amber-950/70 text-amber-300 border-amber-800" },
  ready: { label: "3D Ready", cls: "bg-emerald-950/70 text-emerald-300 border-emerald-800" },
  error: { label: "Error", cls: "bg-rose-950/70 text-rose-300 border-rose-800" },
};

export default function DashboardPage() {
  const router = useRouter();
  const [projects, setProjects] = useState<ProjectMetadata[]>([]);
  const [samples, setSamples] = useState<SamplePlanInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [showNewModal, setShowNewModal] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameVal, setRenameVal] = useState("");
  const [busySample, setBusySample] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fetchAll = async () => {
    try {
      const [p, s] = await Promise.all([api.listProjects(), api.listSamples()]);
      setProjects(p);
      setSamples(s);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Backend unreachable. Start FastAPI on port 8000.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchAll();
  }, []);

  // Keep status badges current while any project is analysing or generating
  const anyBusy = projects.some((p) => p.status === "analyzing" || p.status === "generating_3d");
  useEffect(() => {
    if (!anyBusy) return;
    const t = setInterval(async () => {
      try {
        setProjects(await api.listProjects());
      } catch {
        // transient; the next tick retries
      }
    }, 2000);
    return () => clearInterval(t);
  }, [anyBusy]);

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    setCreating(true);
    try {
      const proj = await api.createProject(newName.trim());
      setShowNewModal(false);
      setNewName("");
      router.push(`/project/${proj.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create project");
    } finally {
      setCreating(false);
    }
  };

  const handleQuickUpload = async () => {
    try {
      const proj = await api.createProject(`Floor Plan ${projects.length + 1}`);
      router.push(`/project/${proj.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create project");
    }
  };

  const handleRename = async (id: string) => {
    if (!renameVal.trim()) {
      setRenamingId(null);
      return;
    }
    try {
      await api.renameProject(id, renameVal.trim());
      setRenamingId(null);
      fetchAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rename failed");
    }
  };

  const handleDelete = async (id: string, name: string) => {
    if (!confirm(`Delete project "${name}"? This cannot be undone.`)) return;
    try {
      await api.deleteProject(id);
      setProjects((prev) => prev.filter((p) => p.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  };

  const handleLoadSample = async (filename: string) => {
    setBusySample(filename);
    try {
      const proj = await api.loadSample(filename);
      router.push(`/project/${proj.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sample");
      setBusySample(null);
    }
  };

  const recentReady = projects.filter((p) => p.status === "ready").slice(0, 3);

  return (
    <div className="min-h-screen bg-[#090b0f] text-slate-100 flex flex-col">
      {/* Header */}
      <header className="border-b border-slate-800/80 bg-[#0d1017]/90 backdrop-blur sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-cyan-500 to-blue-600 flex items-center justify-center shadow-lg shadow-cyan-500/20">
              <Building2 className="w-5 h-5 text-white" />
            </div>
            <div>
              <h1 className="text-base font-semibold tracking-tight text-white">
                ArchiVision
              </h1>
              <p className="text-[11px] text-slate-400">
                2D Architectural Plan to Interactive 3D Studio
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={handleQuickUpload}
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 transition"
            >
              <Upload className="w-3.5 h-3.5 text-cyan-400" />
              Upload Floor Plan
            </button>
            <button
              onClick={() => setShowNewModal(true)}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950 transition shadow-lg shadow-cyan-500/20"
            >
              <Plus className="w-4 h-4" />
              New Project
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl w-full mx-auto px-6 py-8 flex-1 space-y-8">
        {error && (
          <div className="p-4 rounded-xl bg-rose-950/50 border border-rose-800/80 text-rose-200 text-sm flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <AlertCircle className="w-4 h-4 text-rose-400 shrink-0" />
              <span>{error}</span>
            </div>
            <button
              onClick={() => setError(null)}
              className="text-xs text-rose-300 hover:text-white underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Sample Floor Plans */}
        {samples.length > 0 && (
          <section className="rounded-xl border border-slate-800/90 bg-[#0e1219] p-5">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-cyan-400" />
                <h2 className="text-sm font-semibold text-white">
                  Sample Architectural Floor Plans
                </h2>
                <span className="text-xs text-slate-400">
                  — Test PNG, Vector PDF, and DXF CAD pipelines in one click
                </span>
              </div>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              {samples.map((s) => {
                const Icon =
                  s.format === "DXF"
                    ? FileCode2
                    : s.format === "PDF"
                    ? FileText
                    : FileImage;
                const isBusy = busySample === s.filename;
                return (
                  <button
                    key={s.filename}
                    onClick={() => handleLoadSample(s.filename)}
                    disabled={!!busySample}
                    className="flex items-center justify-between p-3.5 rounded-lg bg-[#131822] hover:bg-[#181f2c] border border-slate-800 hover:border-cyan-500/50 text-left transition group disabled:opacity-60"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="w-9 h-9 rounded-lg bg-slate-800/90 flex items-center justify-center shrink-0 group-hover:bg-cyan-500/15">
                        <Icon className="w-4 h-4 text-cyan-400" />
                      </div>
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-slate-100 truncate">
                          {s.filename}
                        </div>
                        <div className="text-[11px] text-slate-400">
                          {s.format} · {s.floors > 1 ? `${s.floors} floors, one drawing each` : `${s.size_kb} KB`}
                        </div>
                      </div>
                    </div>
                    <span className="text-[11px] font-medium text-cyan-400 shrink-0 ml-2">
                      {isBusy ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        "Load →"
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>
        )}

        {/* Recently Generated 3D Models */}
        {recentReady.length > 0 && (
          <section>
            <h2 className="text-sm font-semibold text-slate-200 mb-3 flex items-center gap-2">
              <Box className="w-4 h-4 text-emerald-400" />
              Recently Generated 3D Models
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {recentReady.map((p) => (
                <div
                  key={`recent-${p.id}`}
                  onClick={() => router.push(`/project/${p.id}`)}
                  className="cursor-pointer rounded-xl border border-emerald-900/50 bg-gradient-to-br from-[#0f161d] to-[#0c1017] hover:border-emerald-500/60 p-4 transition flex items-center justify-between"
                >
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-white truncate">
                      {p.name}
                    </div>
                    <div className="text-xs text-slate-400 mt-0.5">
                      {p.room_count} rooms · {p.wall_count} walls
                    </div>
                  </div>
                  <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-400">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    Open 3D
                  </span>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* All Projects */}
        <section>
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
              <Layers className="w-4 h-4 text-cyan-400" />
              Projects ({projects.length})
            </h2>
          </div>

          {loading ? (
            <div className="py-20 flex flex-col items-center justify-center text-slate-400 gap-3">
              <Loader2 className="w-6 h-6 animate-spin text-cyan-400" />
              <span className="text-sm">Loading architectural projects...</span>
            </div>
          ) : projects.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0d1118] py-16 px-6 text-center">
              <FolderPlus className="w-10 h-10 text-slate-600 mx-auto mb-3" />
              <h3 className="text-base font-semibold text-slate-200">
                No architectural projects yet
              </h3>
              <p className="text-sm text-slate-400 mt-1 max-w-md mx-auto">
                Create a new project or load one of the sample floor plans above to
                convert a 2D drawing into an interactive 3D house model.
              </p>
              <button
                onClick={() => setShowNewModal(true)}
                className="mt-5 inline-flex items-center gap-2 px-4 py-2.5 rounded-lg text-xs font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950 transition"
              >
                <Plus className="w-4 h-4" />
                Create First Project
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
              {projects.map((p) => {
                const st = STATUS_STYLE[p.status] || STATUS_STYLE.created;
                const thumb = api.previewUrl(p.thumbnail_url);
                return (
                  <div
                    key={p.id}
                    className="rounded-xl border border-slate-800/90 bg-[#0e1219] hover:border-slate-700 transition overflow-hidden flex flex-col group"
                  >
                    {/* Thumbnail */}
                    <div
                      onClick={() => router.push(`/project/${p.id}`)}
                      className="h-44 bg-[#141923] relative cursor-pointer overflow-hidden border-b border-slate-800/80 flex items-center justify-center"
                    >
                      {thumb ? (
                        <img
                          src={thumb}
                          alt={p.name}
                          className="w-full h-full object-contain p-2 bg-white/95 group-hover:scale-[1.02] transition-transform duration-300"
                        />
                      ) : (
                        <div className="flex flex-col items-center gap-2 text-slate-600">
                          <Building2 className="w-9 h-9" />
                          <span className="text-[11px] uppercase tracking-wider">
                            No Plan Uploaded
                          </span>
                        </div>
                      )}
                      <span
                        className={`absolute top-3 right-3 px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${st.cls}`}
                      >
                        {st.label}
                      </span>
                    </div>

                    {/* Body */}
                    <div className="p-4 flex-1 flex flex-col justify-between gap-3">
                      <div>
                        {renamingId === p.id ? (
                          <div className="flex items-center gap-1.5">
                            <input
                              value={renameVal}
                              onChange={(e) => setRenameVal(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter") handleRename(p.id);
                                if (e.key === "Escape") setRenamingId(null);
                              }}
                              autoFocus
                              className="flex-1 px-2 py-1 text-sm bg-slate-900 border border-cyan-500 rounded text-white outline-none"
                            />
                            <button
                              onClick={() => handleRename(p.id)}
                              className="px-2 py-1 text-xs bg-cyan-500 text-slate-950 font-semibold rounded"
                            >
                              Save
                            </button>
                          </div>
                        ) : (
                          <div className="flex items-center justify-between gap-2">
                            <h3
                              onClick={() => router.push(`/project/${p.id}`)}
                              className="text-sm font-semibold text-white truncate cursor-pointer hover:text-cyan-400 transition"
                            >
                              {p.name}
                            </h3>
                            <button
                              onClick={() => {
                                setRenamingId(p.id);
                                setRenameVal(p.name);
                              }}
                              title="Rename project"
                              className="p-1 text-slate-500 hover:text-slate-200 transition"
                            >
                              <Edit3 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        )}
                        <p className="text-xs text-slate-400 mt-1 truncate">
                          {p.source_filename || p.status_message}
                        </p>
                      </div>

                      <div className="flex items-center justify-between pt-2 border-t border-slate-800/70 text-[11px] text-slate-400">
                        <div className="flex items-center gap-3">
                          <span>{p.wall_count} walls</span>
                          <span>{p.room_count} rooms</span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="flex items-center gap-1">
                            <Clock className="w-3 h-3" />
                            {new Date(p.updated_at).toLocaleDateString()}
                          </span>
                          <button
                            onClick={() => handleDelete(p.id, p.name)}
                            title="Delete project"
                            className="p-1 text-slate-500 hover:text-rose-400 transition"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </main>

      {/* New Project Modal */}
      {showNewModal && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <form
            onSubmit={handleCreateProject}
            className="w-full max-w-md rounded-2xl border border-slate-800 bg-[#10141d] p-6 space-y-4 shadow-2xl"
          >
            <h2 className="text-base font-semibold text-white">
              Create New Architectural Project
            </h2>
            <div>
              <label className="block text-xs font-medium text-slate-400 mb-1.5">
                Project Name
              </label>
              <input
                type="text"
                required
                placeholder="e.g., Modern 2BHK Villa"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                autoFocus
                className="w-full px-3.5 py-2.5 rounded-lg bg-[#090c11] border border-slate-700 focus:border-cyan-500 text-sm text-white outline-none"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowNewModal(false)}
                className="px-4 py-2 rounded-lg text-xs font-medium text-slate-300 hover:bg-slate-800"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={creating || !newName.trim()}
                className="px-4 py-2 rounded-lg text-xs font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950 disabled:opacity-50"
              >
                {creating ? "Creating..." : "Create & Upload Plan"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
