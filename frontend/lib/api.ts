import type {
  ChecksReport,
  ArchitecturalConfig,
  DesignModel,
  DesignOption,
  DiagnosticReport,
  IARModel,
  ModelCustomization,
  PlanVersion,
  QuantitiesReport,
  ProjectDetail,
  ProjectMetadata,
  SamplePlanInfo,
  Scene3DData,
  ShareLink,
  SharedModel,
} from "@/types/architecture";

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "";

type ValidationIssue = { loc?: (string | number)[]; msg?: string };

/** Turn FastAPI error bodies (string or 422 validation list) into readable text. */
function formatDetail(detail: unknown): string | null {
  if (!detail) return null;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: ValidationIssue) => {
        const field = (d.loc || []).filter((x) => x !== "body").slice(-1)[0];
        const msg = (d.msg || "Invalid value").replace(/^Value error, /, "");
        return field ? `${String(field).replace(/_/g, " ")}: ${msg}` : msg;
      })
      .join("; ");
  }
  return JSON.stringify(detail);
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    if (res.status >= 500 || res.status === 404) {
      detail =
        res.status === 404
          ? "Not found."
          : "The ArchiVision backend returned an error or is not running (expected at http://127.0.0.1:8000).";
    }
    try {
      const data = await res.json();
      detail = formatDetail(data?.detail) ?? detail;
    } catch {
      // non-JSON body (e.g. proxy error page)
    }
    throw new Error(detail);
  }
  return res.json();
}

async function request(input: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(input, init);
  } catch {
    throw new Error(
      "Cannot reach the ArchiVision backend. Start it with: uvicorn app.main:app --port 8000"
    );
  }
}

export type ExportFormat = "glb" | "gltf" | "obj" | "ifc" | "dxf" | "pdf" | "sheets" | "csv" | "preview";
export type PaperSize = "A4" | "A3" | "A2" | "A1";

export const api = {
  previewUrl(path?: string | null): string | null {
    if (!path) return null;
    if (path.startsWith("http")) return path;
    return `${API_BASE}${path}`;
  },

  async listProjects(): Promise<ProjectMetadata[]> {
    const data = await handleResponse<{ projects: ProjectMetadata[] }>(
      await request(`${API_BASE}/api/projects`, { cache: "no-store" })
    );
    return data.projects;
  },

  async createProject(name: string, description?: string): Promise<ProjectDetail> {
    return handleResponse<ProjectDetail>(
      await request(`${API_BASE}/api/projects`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, description }),
      })
    );
  },

  async getProject(id: string): Promise<ProjectDetail> {
    return handleResponse<ProjectDetail>(
      await request(`${API_BASE}/api/projects/${id}`, { cache: "no-store" })
    );
  },

  async renameProject(id: string, name: string): Promise<ProjectMetadata> {
    return handleResponse<ProjectMetadata>(
      await request(`${API_BASE}/api/projects/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      })
    );
  },

  async deleteProject(id: string): Promise<void> {
    await handleResponse(
      await request(`${API_BASE}/api/projects/${id}`, { method: "DELETE" })
    );
  },

  async uploadFile(
    file: File,
    projectId?: string,
    floor = 0
  ): Promise<{
    project_id: string;
    filename: string;
    size_bytes: number;
    source_type: string;
    preview_url: string | null;
  }> {
    const form = new FormData();
    form.append("file", file);
    if (projectId) form.append("project_id", projectId);
    form.append("floor", String(floor));
    return handleResponse(
      await request(`${API_BASE}/api/upload`, { method: "POST", body: form })
    );
  },

  /** Without a floor, every drawing that has not been read yet is analysed (or all of them). */
  async startAnalysis(projectId: string, floor?: number): Promise<{ project_id: string; status: string }> {
    const query = floor === undefined ? "" : `?floor=${floor}`;
    return handleResponse(
      await request(`${API_BASE}/api/analyze/${projectId}${query}`, { method: "POST" })
    );
  },

  async getAnalysis(projectId: string): Promise<{
    project_id: string;
    status: string;
    progress: number;
    status_message: string;
    error_message?: string | null;
    preview_url?: string | null;
    iar?: IARModel | null;
  }> {
    return handleResponse(
      await request(`${API_BASE}/api/analysis/${projectId}`, { cache: "no-store" })
    );
  },

  async updateArchitecture(
    projectId: string,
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
  ): Promise<{ project_id: string; iar: IARModel; customization: ModelCustomization }> {
    return handleResponse(
      await request(`${API_BASE}/api/architecture/${projectId}/update`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      })
    );
  },

  async removeSource(projectId: string, floor = 0): Promise<ProjectMetadata> {
    return handleResponse(
      await request(`${API_BASE}/api/projects/${projectId}/source?floor=${floor}`, { method: "DELETE" })
    );
  },

  async choosePdfPage(projectId: string, floor: number, page: number): Promise<ProjectDetail> {
    return handleResponse(
      await request(`${API_BASE}/api/projects/${projectId}/floors/${floor}/page/${page}`, { method: "POST" })
    );
  },

  async floorsFromPdf(projectId: string): Promise<ProjectDetail> {
    return handleResponse(
      await request(`${API_BASE}/api/projects/${projectId}/floors/from-pdf`, { method: "POST" })
    );
  },

  async alignFloor(projectId: string, iar: IARModel, floor: number): Promise<{ iar: IARModel; matched: number }> {
    return handleResponse(
      await request(`${API_BASE}/api/architecture/${projectId}/align-floor?floor=${floor}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ iar }),
      })
    );
  },

  async recomputeRooms(projectId: string, iar: IARModel): Promise<{ iar: IARModel }> {
    return handleResponse(
      await request(`${API_BASE}/api/architecture/${projectId}/recompute-rooms`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ iar }),
      })
    );
  },

  async autoPopulateFurniture(projectId: string) {
    return handleResponse<{
      furniture: ModelCustomization["furniture"];
      furniture_origin: [number, number];
    }>(
      await request(`${API_BASE}/api/architecture/${projectId}/auto-furniture`, {
        method: "POST",
      })
    );
  },

  async generate3D(projectId: string): Promise<{ project_id: string; status: string }> {
    return handleResponse(
      await request(`${API_BASE}/api/generate-3d/${projectId}`, { method: "POST" })
    );
  },

  async getModel(projectId: string): Promise<{
    project_id: string;
    status: string;
    scene: Scene3DData | null;
    iar: IARModel | null;
    customization: ModelCustomization;
  }> {
    return handleResponse(
      await request(`${API_BASE}/api/model/${projectId}`, { cache: "no-store" })
    );
  },

  exportUrl(projectId: string, format: ExportFormat, paper?: PaperSize): string {
    return `${API_BASE}/api/export/${projectId}?format=${format}${paper ? `&paper=${paper}` : ""}`;
  },

  async getChecks(projectId: string): Promise<ChecksReport> {
    return handleResponse(await request(`${API_BASE}/api/projects/${projectId}/checks`, { cache: "no-store" }));
  },

  async getQuantities(projectId: string): Promise<QuantitiesReport> {
    return handleResponse(await request(`${API_BASE}/api/quantities/${projectId}`, { cache: "no-store" }));
  },

  async listVersions(projectId: string): Promise<PlanVersion[]> {
    const data = await handleResponse<{ versions: PlanVersion[] }>(
      await request(`${API_BASE}/api/architecture/${projectId}/versions`, { cache: "no-store" })
    );
    return data.versions;
  },

  async restoreVersion(projectId: string, versionId: string): Promise<{ iar: IARModel }> {
    return handleResponse(
      await request(`${API_BASE}/api/architecture/${projectId}/versions/${versionId}/restore`, { method: "POST" })
    );
  },

  async listOptions(projectId: string): Promise<DesignOption[]> {
    const data = await handleResponse<{ options: DesignOption[] }>(
      await request(`${API_BASE}/api/projects/${projectId}/options`, { cache: "no-store" })
    );
    return data.options;
  },

  async saveOption(projectId: string, name: string): Promise<DesignOption> {
    return handleResponse(
      await request(`${API_BASE}/api/projects/${projectId}/options`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      })
    );
  },

  async deleteOption(projectId: string, optionId: string): Promise<void> {
    await handleResponse(await request(`${API_BASE}/api/projects/${projectId}/options/${optionId}`, { method: "DELETE" }));
  },

  async applyOption(projectId: string, optionId: string): Promise<{ iar: IARModel; customization: ModelCustomization }> {
    return handleResponse(
      await request(`${API_BASE}/api/projects/${projectId}/options/${optionId}/apply`, { method: "POST" })
    );
  },

  /** `current`, a saved option or an earlier plan version. */
  async getDesign(projectId: string, optionId: string): Promise<DesignModel> {
    return handleResponse(
      await request(`${API_BASE}/api/projects/${projectId}/options/${optionId}/model`, { cache: "no-store" })
    );
  },

  async getShare(projectId: string): Promise<ShareLink | null> {
    const data = await handleResponse<{ share: ShareLink | null }>(
      await request(`${API_BASE}/api/projects/${projectId}/share`, { cache: "no-store" })
    );
    return data.share;
  },

  async setShare(projectId: string, on: boolean): Promise<ShareLink | null> {
    const data = await handleResponse<{ share: ShareLink | null }>(
      await request(`${API_BASE}/api/projects/${projectId}/share`, { method: on ? "POST" : "DELETE" })
    );
    return data.share;
  },

  async getShared(token: string): Promise<SharedModel> {
    return handleResponse(await request(`${API_BASE}/api/shared/${encodeURIComponent(token)}`, { cache: "no-store" }));
  },

  async listSamples(): Promise<SamplePlanInfo[]> {
    const data = await handleResponse<{ samples: SamplePlanInfo[] }>(
      await request(`${API_BASE}/api/samples`, { cache: "no-store" })
    );
    return data.samples;
  },

  async loadSample(filename: string): Promise<ProjectMetadata> {
    return handleResponse(
      await request(`${API_BASE}/api/samples/${encodeURIComponent(filename)}/load`, {
        method: "POST",
      })
    );
  },

  async getDiagnostics(projectId: string, floor = 0): Promise<DiagnosticReport> {
    return handleResponse(
      await request(`${API_BASE}/api/diagnostics/${projectId}?floor=${floor}`, { cache: "no-store" })
    );
  },

  furnitureGlbUrl(kind: string): string {
    // Raise the number when the models change: browsers keep the old files for days
    return `${API_BASE}/api/assets/furniture/${encodeURIComponent(kind)}.glb?v=3`;
  },
};
