export interface CameraView {
  position: [number, number, number];
  target: [number, number, number];
  zoom: number;
}

/** Keeps the cameras of several 3D views on the same spot. */
export class CameraLink {
  private views = new Map<string, (v: CameraView) => void>();

  subscribe(id: string, apply: (v: CameraView) => void): () => void {
    this.views.set(id, apply);
    return () => void this.views.delete(id);
  }

  publish(from: string, view: CameraView) {
    for (const [id, apply] of this.views) if (id !== from) apply(view);
  }
}
