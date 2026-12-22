import { create } from "zustand";
import { api } from "@/lib/api";
import type { SunStudy } from "@/lib/sun";
import type {
  ArchitecturalConfig,
  IARModel,
  ModelCustomization,
  ProjectDetail,
  ProjectStatus,
  Scene3DData,
} from "@/types/architecture";

export type WorkflowStage = "upload" | "analyze" | "configure" | "view3d";

export interface View3DSettings {
  mode: "structural" | "realistic";
  cameraMode: "perspective" | "orthographic";
  cameraPreset: "isometric" | "top" | "front" | "side";
  cameraTrigger: number;
  showWalls: boolean;
  showRoof: boolean;
  showCeilings: boolean;
  cutaway: boolean;
  showLabels: boolean;
  sun: SunStudy;
  backdrop: "dark" | "sky" | "white";
  firstPerson: boolean;
  visibleFloor: "all" | number;
  selectedRoomId: string | null;
  isolatedRoomId: string | null;
  selectedFurnitureId: string | null;
}

export const BUSY_STATUSES: ProjectStatus[] = ["analyzing", "generating_3d"];

const DEFAULT_CUSTOMIZATION: ModelCustomization = {
  wall_color: "#f1efe9",
  exterior_wall_color: "#dcd7cd",
  wall_material: "plaster",
  floor_material: "hardwood",
  floor_color: "#b88b5a",
  ceiling_color: "#fafafa",
  roof_color: "#5b6472",
  door_style: "standard",
  door_color: "#6b4c35",
  window_style: "casement",
  window_frame_color: "#2b2f36",
  lighting_preset: "daylight",
  room_finishes: {},
  furniture: [],
  furniture_origin: null,
  cost_rates: {},
  currency: "USD",
  check_limits: {},
  title_block: { client: "", address: "", drawn_by: "", number: "", revision: "" },
};

export const DEFAULT_VIEW: View3DSettings = {
  mode: "realistic",
  cameraMode: "perspective",
  cameraPreset: "isometric",
  cameraTrigger: 0,
  showWalls: true,
  showRoof: false,
  showCeilings: false,
  cutaway: false,
  showLabels: false,
  sun: { enabled: false, latitude: 40, month: 6, hour: 15, planTopBearing: 0 },
  backdrop: "dark",
  firstPerson: false,
  visibleFloor: "all",
  selectedRoomId: null,
  isolatedRoomId: null,
  selectedFurnitureId: null,
};

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const POLL_INTERVAL_MS = 600;
const POLL_TIMEOUT_MS = 10 * 60 * 1000;

function stageForStatus(status: ProjectStatus, hasIar: boolean, hasScene: boolean): WorkflowStage {
  if (status === "ready" && hasScene) return "view3d";
  if (hasIar) return "analyze";
  return "upload";
}

interface ProjectState {
  project: ProjectDetail | null;
  iar: IARModel | null;
  /** The plan as the server has it. Edits are unsaved while `iar` is a different object. */
  savedIar: IARModel | null;
  scene: Scene3DData | null;
  customization: ModelCustomization;
  /** True when customization has local edits that are not yet saved. */
  customizationDirty: boolean;
  activeStage: WorkflowStage;
  loading: boolean;
  error: string | null;
  view3d: View3DSettings;

  setStage: (stage: WorkflowStage) => void;
  setIAR: (iar: IARModel) => void;
  setCustomization: (custom: ModelCustomization) => void;
  setError: (error: string | null) => void;
  updateView3D: (patch: Partial<View3DSettings>) => void;
  triggerCameraPreset: (preset: View3DSettings["cameraPreset"]) => void;

  /** `keepStage` reloads the data without moving the user to another step. */
  loadProject: (id: string, keepStage?: boolean) => Promise<void>;
  refreshStatus: (id: string) => Promise<ProjectStatus | null>;
  waitWhileBusy: (id: string) => Promise<ProjectStatus | null>;
  runAnalysis: (id: string, floor?: number) => Promise<boolean>;
  /** Saves pending 2D edits, so that server-side work on other floors does not discard them. */
  savePendingEdits: (id: string) => Promise<boolean>;
  saveIARAndConfig: (
    id: string,
    payload: {
      iar?: IARModel;
      config?: ArchitecturalConfig;
      customization?: ModelCustomization;
      scale_calibration?: {
        point1_px: [number, number];
        point2_px: [number, number];
        distance_meters: number;
        floor?: number;
      };
    }
  ) => Promise<boolean>;
  saveCustomization: (id: string) => Promise<boolean>;
  restoreVersion: (id: string, versionId: string) => Promise<boolean>;
  /** Continue from a saved design option and build its 3D model. */
  applyOption: (id: string, optionId: string) => Promise<boolean>;
  generateAndLoad3D: (id: string) => Promise<boolean>;
  load3DModel: (id: string) => Promise<void>;
  reset: () => void;
}

export const useProjectStore = create<ProjectState>((set, get) => ({
  project: null,
  iar: null,
  savedIar: null,
  scene: null,
  customization: DEFAULT_CUSTOMIZATION,
  customizationDirty: false,
  activeStage: "upload",
  loading: false,
  error: null,
  view3d: DEFAULT_VIEW,

  setStage: (stage) => set({ activeStage: stage }),
  setIAR: (iar) => set({ iar }),
  setCustomization: (customization) => set({ customization, customizationDirty: true }),
  setError: (error) => set({ error }),
  updateView3D: (patch) => set((s) => ({ view3d: { ...s.view3d, ...patch } })),
  triggerCameraPreset: (preset) =>
    set((s) => ({
      view3d: { ...s.view3d, cameraPreset: preset, cameraTrigger: s.view3d.cameraTrigger + 1 },
    })),

  loadProject: async (id, keepStage = false) => {
    // Never show the previous project's data while the next one loads
    const switching = get().project?.id !== id;
    set({
      loading: true,
      error: null,
      ...(switching
        ? {
            project: null,
            iar: null,
            savedIar: null,
            scene: null,
            customization: DEFAULT_CUSTOMIZATION,
            customizationDirty: false,
            view3d: DEFAULT_VIEW,
          }
        : {}),
    });
    try {
      const proj = await api.getProject(id);
      let scene: Scene3DData | null = null;
      if (proj.iar) {
        try {
          scene = (await api.getModel(id)).scene;
        } catch {
          scene = null;
        }
      }
      // Some drawings may have failed while the others were read
      const partial = (proj.iar && proj.status === "analyzed" && proj.error_message) || null;
      set({
        project: proj,
        iar: proj.iar ?? null,
        savedIar: proj.iar ?? null,
        scene,
        customization: proj.customization ?? DEFAULT_CUSTOMIZATION,
        customizationDirty: false,
        ...(keepStage
          ? {}
          : { activeStage: partial ? "upload" : stageForStatus(proj.status, Boolean(proj.iar), Boolean(scene)) }),
        error: partial,
        loading: false,
      });
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Failed to load project" });
    }
  },

  refreshStatus: async (id: string) => {
    try {
      const res = await api.getAnalysis(id);
      set((s) => ({
        project: s.project
          ? {
              ...s.project,
              status: res.status as ProjectStatus,
              progress: res.progress,
              status_message: res.status_message,
              error_message: res.error_message,
              preview_url: res.preview_url ?? s.project.preview_url,
            }
          : null,
      }));
      return res.status as ProjectStatus;
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Failed to check project status" });
      return null;
    }
  },

  waitWhileBusy: async (id: string) => {
    const started = Date.now();
    let status = await get().refreshStatus(id);
    while (status && BUSY_STATUSES.includes(status)) {
      if (Date.now() - started > POLL_TIMEOUT_MS) {
        set({ error: "Processing is taking unusually long. Check the backend logs." });
        return status;
      }
      await sleep(POLL_INTERVAL_MS);
      status = await get().refreshStatus(id);
    }
    return status;
  },

  savePendingEdits: async (id) => {
    const { iar, savedIar } = get();
    return !iar || iar === savedIar || get().saveIARAndConfig(id, { iar });
  },

  runAnalysis: async (id, floor) => {
    set({ error: null });
    try {
      await api.startAnalysis(id, floor);
      const status = await get().waitWhileBusy(id);
      if (status === "error") {
        set({ error: get().project?.error_message || "Analysis failed" });
        return false;
      }
      await get().loadProject(id);
      if (get().project?.error_message) return false;
      set({ activeStage: "analyze" });
      return status === "analyzed";
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Analysis failed" });
      return false;
    }
  },

  saveIARAndConfig: async (id, payload) => {
    set({ loading: true, error: null });
    try {
      const res = await api.updateArchitecture(id, payload);
      const architectureChanged =
        payload.iar !== undefined || payload.config !== undefined || payload.scale_calibration !== undefined;
      set((s) => ({
        iar: res.iar,
        savedIar: res.iar,
        customization: res.customization,
        customizationDirty: false,
        // The server discards the generated model when the architecture changes
        scene: architectureChanged ? null : s.scene,
        project:
          architectureChanged && s.project?.status === "ready"
            ? { ...s.project, status: "analyzed" }
            : s.project,
        loading: false,
      }));
      return true;
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Failed to save changes" });
      return false;
    }
  },

  saveCustomization: async (id) => {
    if (!get().customizationDirty) return true;
    return get().saveIARAndConfig(id, { customization: get().customization });
  },

  applyOption: async (id, optionId) => {
    set({ loading: true, error: null });
    try {
      const res = await api.applyOption(id, optionId);
      set({ iar: res.iar, savedIar: res.iar, customization: res.customization, customizationDirty: false, loading: false });
      return await get().generateAndLoad3D(id);
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Could not switch to that option" });
      return false;
    }
  },

  restoreVersion: async (id, versionId) => {
    set({ loading: true, error: null });
    try {
      const res = await api.restoreVersion(id, versionId);
      set((s) => ({
        iar: res.iar,
        savedIar: res.iar,
        scene: null,
        project: s.project?.status === "ready" ? { ...s.project, status: "analyzed" } : s.project,
        loading: false,
      }));
      return true;
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Could not restore that version" });
      return false;
    }
  },

  generateAndLoad3D: async (id: string) => {
    set({ loading: true, error: null });
    try {
      const curIar = get().iar;
      if (curIar) {
        await api.updateArchitecture(id, { iar: curIar });
      }
      await api.generate3D(id);
      const status = await get().waitWhileBusy(id);
      if (status !== "ready") {
        throw new Error(get().project?.error_message || "3D generation failed on the server");
      }
      const m = await api.getModel(id);
      if (!m.scene) throw new Error("The server reported success but returned no 3D model");
      set((s) => ({
        scene: m.scene,
        iar: m.iar ?? s.iar,
        savedIar: m.iar ?? s.savedIar,
        customization: m.customization ?? s.customization,
        customizationDirty: false,
        project: s.project ? { ...s.project, status: "ready" } : s.project,
        activeStage: "view3d",
        // A pitched roof was chosen on purpose, so show it straight away
        view3d: { ...s.view3d, showRoof: s.view3d.showRoof || (m.scene?.roof.type ?? "flat") !== "flat" },
        loading: false,
      }));
      return true;
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "3D generation failed" });
      return false;
    }
  },

  load3DModel: async (id: string) => {
    const m = await api.getModel(id);
    set((s) => ({
      scene: m.scene,
      iar: m.iar ?? s.iar,
      savedIar: m.iar ?? s.savedIar,
      customization: m.customization ?? s.customization,
      customizationDirty: false,
    }));
  },

  reset: () =>
    set({
      project: null,
      iar: null,
      savedIar: null,
      scene: null,
      customization: DEFAULT_CUSTOMIZATION,
      customizationDirty: false,
      activeStage: "upload",
      loading: false,
      error: null,
      view3d: DEFAULT_VIEW,
    }),
}));
