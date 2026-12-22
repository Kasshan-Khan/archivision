"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Check, Clapperboard, Copy, GitCompare, ImageDown, Link2, Loader2, Play, Square, Trash2, X } from "lucide-react";
import type { Studio, TourPlayback } from "@/features/viewer3d/HouseScene";
import { api } from "@/lib/api";
import { pointInPolygon } from "@/lib/collision";
import { downloadBlob, fileName, pause } from "@/lib/download";
import { recordTour } from "@/lib/recordTour";
import { storeysOf } from "@/lib/stairs";
import { renderStill, type LitRoom } from "@/lib/stillRender";
import { planTour, type Tour, type TourOptions } from "@/lib/tour";
import { useProjectStore, type View3DSettings } from "@/stores/useProjectStore";
import type { DesignOption, ModelCustomization, Scene3DData, ShareLink } from "@/types/architecture";

const SIZES = [
  { id: "hd", label: "Full HD, 1920 × 1080", width: 1920, height: 1080 },
  { id: "4k", label: "4K, 3840 × 2160", width: 3840, height: 2160 },
  { id: "square", label: "Square, 2048 × 2048", width: 2048, height: 2048 },
  { id: "print", label: "Print A4, 3508 × 2480", width: 3508, height: 2480 },
] as const;

const QUALITIES = [
  { id: "draft", label: "Draft", samples: 24 },
  { id: "good", label: "Good", samples: 96 },
  { id: "best", label: "Best", samples: 256 },
] as const;

/** Rooms to light when the picture is taken from inside a storey with its ceiling on. */
function litRooms(scene: Scene3DData, view: View3DSettings, [x, y, z]: number[]): LitRoom[] {
  if (!view.firstPerson && !view.showCeilings) return [];
  const storey = storeysOf(scene).find((s) => y > s.base && y < s.base + s.ceiling_height);
  if (!storey) return [];
  const rooms = scene.floors
    .filter((f) => f.floor === storey.floor)
    .map((f) => ({ polygon: f.vertices_2d, ceilingY: storey.base + storey.ceiling_height, area: f.area_sqm ?? 10, open: f.room_type === "balcony" }));
  const home = rooms.find((r) => pointInPolygon(x, z, r.polygon));
  if (!home || home.open) return [];
  return [home, ...rooms.filter((r) => r !== home && !r.open)];
}

const select = "w-full px-2 py-1.5 rounded-lg bg-[#090c11] border border-slate-700 text-white";
const action =
  "w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-lg font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950 transition disabled:opacity-50";
const secondary =
  "inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg font-medium bg-[#131822] border border-slate-700 text-slate-200 hover:border-cyan-500 transition disabled:opacity-50";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2.5 pb-5 border-b border-slate-800/80 last:border-0">
      <h4 className="font-semibold text-slate-300 uppercase tracking-wider text-[11px]">{title}</h4>
      {children}
    </section>
  );
}

/** False when the app was opened from elsewhere, for example through a tunnel. */
const onThisComputer = () => ["localhost", "127.0.0.1"].includes(window.location.hostname);

function ShareSection({ projectId }: { projectId: string }) {
  const [share, setShare] = useState<ShareLink | null>(null);
  const [network, setNetwork] = useState<string[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const saveCustomization = useProjectStore((s) => s.saveCustomization);

  useEffect(() => {
    let active = true;
    api.getShare(projectId).then((s) => active && setShare(s)).catch(() => undefined);
    return () => {
      active = false;
    };
  }, [projectId]);

  // The sharing server is started separately, so look for it while a link is open
  useEffect(() => {
    if (!share || !onThisComputer()) return;
    let active = true;
    const look = async () => {
      try {
        const res = await fetch("http://localhost:3002/share-status", { cache: "no-store" });
        const data = (await res.json()) as { addresses: string[] };
        if (active) setNetwork(data.addresses);
      } catch {
        if (active) setNetwork(null);
      }
    };
    void look();
    const timer = window.setInterval(look, 5000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [share]);

  const change = async (on: boolean) => {
    setBusy(true);
    setError(null);
    try {
      if (on && !(await saveCustomization(projectId))) throw new Error("Could not save your latest changes, so no link was made.");
      setShare(await api.setShare(projectId, on));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the link");
    } finally {
      setBusy(false);
    }
  };

  const copy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(url);
      setTimeout(() => setCopied(null), 1500);
    } catch {
      setError("The browser did not allow copying. Select the address and copy it yourself.");
    }
  };

  const address = (url: string, label: string) => (
    <div key={url}>
      <div className="text-slate-400 mb-1">{label}</div>
      <div className="flex gap-1.5">
        <input readOnly value={url} onFocus={(e) => e.target.select()} aria-label={label} className={`${select} font-mono text-[11px]`} />
        <button onClick={() => void copy(url)} aria-label="Copy the link" title="Copy the link" className={secondary}>
          {copied === url ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
        </button>
      </div>
    </div>
  );

  return (
    <Section title="Read-only link">
      <p className="text-slate-400 leading-relaxed">
        Visitors can look around, walk through and play the tour. They cannot change anything and see no costs or files.
      </p>
      {error && <p className="p-2 rounded bg-rose-950/40 border border-rose-900 text-rose-200">{error}</p>}
      {!share ? (
        <button onClick={() => void change(true)} disabled={busy} className={action}>
          {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Link2 className="w-4 h-4" />}
          Create a link
        </button>
      ) : (
        <>
          {address(`${window.location.origin}/view/${share.token}`, onThisComputer() ? "On this computer" : "Link")}
          {!onThisComputer() ? (
            <p className="p-2 rounded bg-amber-950/40 border border-amber-800 text-amber-200 leading-relaxed">
              The first part of this address also opens the editor. Give it only to people who may change your projects.
            </p>
          ) : network ? (
            network.length ? (
              network.map((base) => address(`${base}/view/${share.token}`, "For devices on the same network"))
            ) : (
              <p className="text-amber-300">Sharing is on, but this computer is not connected to a network.</p>
            )
          ) : (
            <p className="p-2 rounded bg-[#131822] border border-slate-800 text-slate-400 leading-relaxed">
              To open it on other devices in your network, run <code className="text-cyan-300">npm run share</code> in the frontend
              folder. It serves shared models only, never the editor.
            </p>
          )}
          <p className="text-[10px] text-slate-500">
            The link works while ArchiVision runs on this computer, and always shows the latest saved model.
          </p>
          <button onClick={() => void change(false)} disabled={busy} className={`${secondary} w-full`}>
            <X className="w-3.5 h-3.5" /> Withdraw the link
          </button>
        </>
      )}
    </Section>
  );
}

function OptionsSection({ projectId }: { projectId: string }) {
  const { saveCustomization, applyOption, loading } = useProjectStore();
  const [options, setOptions] = useState<DesignOption[] | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (job: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await job();
      setOptions(await api.listOptions(projectId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    let active = true;
    api
      .listOptions(projectId)
      .then((o) => active && setOptions(o))
      .catch((err) => active && setError(err instanceof Error ? err.message : "Could not load the options"));
    return () => {
      active = false;
    };
  }, [projectId]);

  return (
    <Section title="Design options">
      <p className="text-slate-400 leading-relaxed">
        Keep the design as it is now under a name, change it, then compare the two side by side.
      </p>
      {error && <p className="p-2 rounded bg-rose-950/40 border border-rose-900 text-rose-200">{error}</p>}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!name.trim()) return;
          void run(async () => {
            if (!(await saveCustomization(projectId))) throw new Error("Could not save your latest changes.");
            await api.saveOption(projectId, name.trim());
            setName("");
          });
        }}
        className="flex gap-1.5"
      >
        <input
          value={name}
          maxLength={80}
          onChange={(e) => setName(e.target.value)}
          placeholder="Name, for example “Hip roof”"
          aria-label="Name of the option"
          className={select}
        />
        <button type="submit" disabled={busy || !name.trim()} className={secondary}>
          Keep
        </button>
      </form>
      {options?.map((o) => (
        <div key={o.id} className="p-2.5 rounded-lg bg-[#131822] border border-slate-800 flex items-center gap-2">
          <div className="min-w-0 flex-1">
            <div className="text-white font-medium truncate">{o.name}</div>
            <div className="text-[10px] text-slate-500">{new Date(o.created_at).toLocaleString()}</div>
          </div>
          <button
            disabled={busy || loading}
            onClick={() => {
              if (window.confirm(`Continue from “${o.name}”? The current plan stays available under earlier versions; its colours and furniture are replaced.`)) {
                void run(() => applyOption(projectId, o.id));
              }
            }}
            className="text-cyan-400 hover:underline disabled:opacity-50"
          >
            Use
          </button>
          <button
            disabled={busy}
            aria-label={`Delete ${o.name}`}
            title="Delete this option"
            onClick={() => {
              if (window.confirm(`Delete the option “${o.name}”? This cannot be undone.`)) void run(() => api.deleteOption(projectId, o.id));
            }}
            className="p-1 text-slate-500 hover:text-rose-300"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      ))}
      <Link href={`/project/${projectId}/compare`} className={`${secondary} w-full`}>
        <GitCompare className="w-3.5 h-3.5" /> Compare side by side
      </Link>
    </Section>
  );
}

export default function PresentPanel({
  projectId,
  projectName,
  scene,
  customization,
  view3d,
  updateView3D,
  studio,
  playback,
  setPlayback,
}: {
  projectId: string;
  projectName: string;
  scene: Scene3DData;
  customization: ModelCustomization;
  view3d: View3DSettings;
  updateView3D: (patch: Partial<View3DSettings>) => void;
  studio: React.RefObject<Studio | null>;
  playback: TourPlayback | null;
  setPlayback: (p: TourPlayback | null) => void;
}) {
  const [size, setSize] = useState<(typeof SIZES)[number]["id"]>("hd");
  const [quality, setQuality] = useState<(typeof QUALITIES)[number]["id"]>("good");
  const [parts, setParts] = useState<"both" | "outside" | "inside">("both");
  const [resolution, setResolution] = useState<720 | 1080>(1080);
  const [job, setJob] = useState<{ kind: "still" | "film"; done: number; total: number; started: number } | null>(null);
  const [result, setResult] = useState<{ kind: "still" | "film"; url: string; blob: Blob; name: string; note: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const cancel = useRef<AbortController | null>(null);

  useEffect(() => () => cancel.current?.abort(), []);
  useEffect(() => () => void (result && URL.revokeObjectURL(result.url)), [result]);

  const begin = (kind: "still" | "film") => {
    cancel.current = new AbortController();
    const started = performance.now();
    setError(null);
    setNote(null);
    setJob({ kind, done: 0, total: 1, started });
    return { signal: cancel.current.signal, onProgress: (done: number, total: number) => setJob({ kind, done, total, started }) };
  };
  const fail = (err: unknown) => {
    if (err instanceof DOMException && err.name === "AbortError") return;
    setError(err instanceof Error ? err.message : "That did not work");
  };

  /** The view may still be loading its models when a button is pressed. */
  const openStudio = async () => {
    for (let i = 0; i < 40 && !studio.current; i++) await pause(250);
    if (!studio.current) throw new Error("The 3D view did not start. Reload the page and try again.");
    return studio.current.get();
  };

  const makeImage = async () => {
    const [s, q] = [SIZES.find((x) => x.id === size)!, QUALITIES.find((x) => x.id === quality)!];
    const run = begin("still");
    updateView3D({ selectedRoomId: null, selectedFurnitureId: null });
    try {
      await pause(300); // the selection colours disappear first
      const state = await openStudio();
      const canvas = await renderStill(state, {
        width: s.width,
        height: s.height,
        samples: q.samples,
        rooms: litRooms(scene, view3d, state.camera.position.toArray()),
        ...run,
      });
      const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
      if (!blob) throw new Error("The browser could not save the image. Try a smaller size.");
      setResult({ kind: "still", blob, url: URL.createObjectURL(blob), name: `${fileName(projectName)}_${s.width}x${s.height}.png`, note: `${s.width} × ${s.height}` });
    } catch (err) {
      fail(err);
    } finally {
      setJob(null);
    }
  };

  const plan = useCallback((): Tour | null => {
    const options: TourOptions = { outside: parts !== "inside", inside: parts !== "outside" };
    const tour = planTour(scene, customization.furniture, options);
    if (!tour) setError("There are no rooms to walk through yet. Close the rooms in the 2D review first.");
    else if (tour.unreachable.length) {
      setNote(`No open way to ${tour.unreachable.join(", ")}, so the tour shows ${tour.unreachable.length === 1 ? "it" : "them"} separately at the end.`);
    }
    return tour;
  }, [scene, customization.furniture, parts]);

  const playTour = () => {
    setError(null);
    setNote(null);
    const tour = plan();
    if (tour) setPlayback({ tour, playing: true });
  };

  const makeFilm = async () => {
    const run = begin("film");
    try {
      const tour = plan();
      if (!tour) return;
      setPlayback({ tour, playing: false });
      await pause(900); // doors open, the roof and the garden appear
      const state = await openStudio();
      const blob = await recordTour(state, tour, {
        width: resolution === 1080 ? 1920 : 1280,
        height: resolution,
        fps: 30,
        title: projectName,
        ...run,
      });
      setResult({
        kind: "film",
        blob,
        url: URL.createObjectURL(blob),
        name: `${fileName(projectName)}_tour.mp4`,
        note: `${Math.round(tour.duration)} s, ${(blob.size / 1e6).toFixed(0)} MB`,
      });
    } catch (err) {
      fail(err);
    } finally {
      setPlayback(null);
      setJob(null);
    }
  };

  const share = job ? job.done / Math.max(1, job.total) : 0;
  const left = job && job.done > 2 ? ((performance.now() - job.started) / job.done) * (job.total - job.done) : null;

  return (
    <div className="space-y-5">
      <Section title="Background">
        <div className="grid grid-cols-3 gap-2">
          {(
            [
              ["dark", "Dark"],
              ["sky", "Sky & lawn"],
              ["white", "White"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              onClick={() => updateView3D({ backdrop: id })}
              aria-pressed={view3d.backdrop === id}
              className={`py-2 rounded-lg border ${
                view3d.backdrop === id ? "bg-cyan-500/20 border-cyan-400 text-cyan-200" : "bg-[#131822] border-slate-800 text-slate-300 hover:border-slate-600"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </Section>

      {error && <p className="p-2 rounded bg-rose-950/40 border border-rose-900 text-rose-200">{error}</p>}
      {note && <p className="p-2 rounded bg-amber-950/40 border border-amber-800 text-amber-200">{note}</p>}

      <Section title="High-quality image">
        <p className="text-slate-400 leading-relaxed">
          Renders the current view with soft sunlight, sky light and lamps. Set up the view first, outside or in the walkthrough.
        </p>
        <div className="grid grid-cols-2 gap-2">
          <label>
            <span className="text-slate-400 block mb-1">Size</span>
            <select value={size} onChange={(e) => setSize(e.target.value as typeof size)} className={select}>
              {SIZES.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="text-slate-400 block mb-1">Quality</span>
            <select value={quality} onChange={(e) => setQuality(e.target.value as typeof quality)} className={select}>
              {QUALITIES.map((q) => (
                <option key={q.id} value={q.id}>
                  {q.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <button onClick={() => void makeImage()} disabled={job !== null || playback !== null} className={action}>
          <ImageDown className="w-4 h-4" /> Render image
        </button>
      </Section>

      <Section title="Video tour">
        <p className="text-slate-400 leading-relaxed">
          The camera circles the house, walks in and visits every room it can reach, on all floors. Saved as an MP4 file.
        </p>
        <div className="grid grid-cols-2 gap-2">
          <label>
            <span className="text-slate-400 block mb-1">Shows</span>
            <select value={parts} onChange={(e) => setParts(e.target.value as typeof parts)} className={select}>
              <option value="both">Outside and rooms</option>
              <option value="outside">Outside only</option>
              <option value="inside">Rooms only</option>
            </select>
          </label>
          <label>
            <span className="text-slate-400 block mb-1">Resolution</span>
            <select value={resolution} onChange={(e) => setResolution(Number(e.target.value) as 720 | 1080)} className={select}>
              <option value={1080}>1080p</option>
              <option value={720}>720p</option>
            </select>
          </label>
        </div>
        <div className="grid grid-cols-2 gap-2">
          {playback?.playing ? (
            <button onClick={() => setPlayback(null)} className={secondary}>
              <Square className="w-3.5 h-3.5" /> Stop
            </button>
          ) : (
            <button onClick={playTour} disabled={job !== null} className={secondary}>
              <Play className="w-3.5 h-3.5" /> Play here
            </button>
          )}
          <button onClick={() => void makeFilm()} disabled={job !== null || playback !== null} className={action}>
            <Clapperboard className="w-4 h-4" /> Make video
          </button>
        </div>
      </Section>

      <OptionsSection projectId={projectId} />
      <ShareSection projectId={projectId} />

      {job && (
        <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-6" role="dialog" aria-modal="true" aria-label="Working">
          <div className="w-80 p-5 rounded-xl border border-slate-700 bg-[#0d1118] space-y-3 text-xs">
            <div className="text-sm font-semibold text-white">{job.kind === "still" ? "Rendering the image" : "Filming the tour"}</div>
            <div className="h-2 rounded bg-slate-800 overflow-hidden" role="progressbar" aria-valuenow={Math.round(share * 100)} aria-valuemin={0} aria-valuemax={100}>
              <div className="h-full bg-cyan-400" style={{ width: `${share * 100}%` }} />
            </div>
            <div className="flex justify-between text-slate-400">
              <span>{Math.round(share * 100)}%</span>
              <span>{left === null ? "" : left > 90_000 ? `about ${Math.round(left / 60_000)} min left` : `about ${Math.ceil(left / 1000)} s left`}</span>
            </div>
            <button onClick={() => cancel.current?.abort()} className={`${secondary} w-full`}>
              Cancel
            </button>
          </div>
        </div>
      )}

      {result && (
        <div className="fixed inset-0 z-50 bg-black/80 flex flex-col items-center justify-center gap-4 p-6" role="dialog" aria-modal="true" aria-label="Result">
          {result.kind === "still" ? (
            <img src={result.url} alt="Rendered view of the house" className="max-w-full max-h-[80vh] rounded-lg shadow-2xl" />
          ) : (
            <video src={result.url} controls autoPlay muted className="max-w-full max-h-[80vh] rounded-lg shadow-2xl" />
          )}
          <div className="flex items-center gap-3 text-xs">
            <span className="text-slate-400">{result.note}</span>
            <button onClick={() => downloadBlob(result.blob, result.name)} className={`${action} !w-auto`}>
              <ImageDown className="w-4 h-4" /> {result.kind === "still" ? "Save PNG" : "Save MP4"}
            </button>
            <button onClick={() => setResult(null)} className={secondary}>
              Close
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
