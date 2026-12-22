import * as THREE from "three";
import type { RootState } from "@react-three/fiber";
import { Mp4Writer } from "@/lib/mp4";
import type { Tour, TourPose } from "@/lib/tour";

export function applyPose(camera: THREE.Camera, pose: TourPose) {
  camera.position.set(...pose.eye);
  camera.up.set(0, 1, 0);
  camera.lookAt(...pose.look);
  if (camera instanceof THREE.PerspectiveCamera && Math.abs(camera.fov - pose.fov) > 0.01) {
    camera.fov = pose.fov;
    camera.updateProjectionMatrix();
  }
}

export interface RecordOptions {
  width: number;
  height: number;
  fps: number;
  /** Shown at the start of the film. */
  title: string;
  onProgress: (done: number, total: number) => void;
  signal: AbortSignal;
}

/** H.264 plays everywhere, VP9 is the fallback for browsers built without it. */
const CODECS = ["avc1.640028", "avc1.4d0028", "avc1.42e028", "vp09.00.40.08"];

async function pickEncoder(o: RecordOptions): Promise<VideoEncoderConfig | null> {
  if (typeof VideoEncoder === "undefined") return null;
  for (const codec of CODECS) {
    const config: VideoEncoderConfig = {
      codec,
      width: o.width,
      height: o.height,
      framerate: o.fps,
      bitrate: Math.round(o.width * o.height * o.fps * 0.2),
      latencyMode: "quality",
      ...(codec.startsWith("avc1") ? { avc: { format: "avc" as const } } : {}),
    };
    try {
      if ((await VideoEncoder.isConfigSupported(config)).supported) return config;
    } catch {
      // Unknown codec string in this browser; try the next one
    }
  }
  return null;
}

/** Name in the lower left corner, faded in and out. */
function drawCaption(ctx: CanvasRenderingContext2D, label: string, opacity: number, scale: number, large = false) {
  if (!label || opacity <= 0) return;
  const size = Math.round((large ? 46 : 30) * scale);
  ctx.save();
  ctx.globalAlpha = opacity;
  ctx.font = `600 ${size}px system-ui, sans-serif`;
  const width = ctx.measureText(label).width + size * 1.4;
  const height = size * 1.9;
  const [x, y] = [48 * scale, ctx.canvas.height - 48 * scale - height];
  ctx.fillStyle = "rgba(11, 15, 22, 0.72)";
  ctx.beginPath();
  ctx.roundRect(x, y, width, height, height * 0.22);
  ctx.fill();
  ctx.fillStyle = "#ffffff";
  ctx.textBaseline = "middle";
  ctx.fillText(label, x + size * 0.7, y + height / 2 + size * 0.04);
  ctx.restore();
}

/**
 * Films the tour frame by frame. The film has the same smooth speed on every computer, because each
 * frame is drawn in full before the next one, however long that takes.
 */
export async function recordTour(state: RootState, tour: Tour, o: RecordOptions): Promise<Blob> {
  const config = await pickEncoder(o);
  if (!config) {
    throw new Error("This browser cannot make videos. Use a current Chrome or Edge, and open ArchiVision at localhost.");
  }
  const { gl, scene, camera } = state;
  const frames = Math.max(2, Math.round(tour.duration * o.fps));
  const writer = new Mp4Writer(o.width, o.height, o.fps, config.codec);
  let failure: unknown = null;
  const encoder = new VideoEncoder({
    output: (chunk, meta) => {
      const data = new Uint8Array(chunk.byteLength);
      chunk.copyTo(data);
      const d = meta?.decoderConfig?.description;
      if (d && !writer.description) {
        writer.description = ArrayBuffer.isView(d)
          ? new Uint8Array(d.buffer.slice(d.byteOffset, d.byteOffset + d.byteLength) as ArrayBuffer)
          : new Uint8Array(d as ArrayBuffer);
      }
      writer.add(data, chunk.type === "key");
    },
    error: (e) => {
      failure = e;
    },
  });
  encoder.configure(config);

  const page = document.createElement("canvas");
  page.width = o.width;
  page.height = o.height;
  const ctx = page.getContext("2d", { alpha: false })!;
  const film = (camera as THREE.PerspectiveCamera).clone();
  film.aspect = o.width / o.height;
  const before = { size: gl.getSize(new THREE.Vector2()), ratio: gl.getPixelRatio(), loop: state.frameloop };
  const scale = o.height / 1080;

  state.setFrameloop("never");
  try {
    gl.setPixelRatio(1);
    gl.setSize(o.width, o.height, false);
    let caption = "";
    let since = 0;
    for (let i = 0; i < frames; i++) {
      if (o.signal.aborted) throw new DOMException("Cancelled", "AbortError");
      if (failure) throw failure;
      const t = i / o.fps;
      const pose = tour.pose(t);
      applyPose(film, pose);
      film.updateProjectionMatrix();
      gl.render(scene, film);
      ctx.drawImage(gl.domElement, 0, 0, o.width, o.height);
      if (pose.caption !== caption) [caption, since] = [pose.caption, t];
      drawCaption(ctx, caption, Math.min(1, (t - since) / 0.4) * Math.min(1, Math.max(0, since + 3.4 - t) / 0.5), scale);
      drawCaption(ctx, o.title, caption ? 0 : Math.min(1, t / 0.6) * Math.min(1, Math.max(0, 4.5 - t) / 0.6), scale, true);
      const picture = new VideoFrame(page, { timestamp: Math.round((i * 1e6) / o.fps), duration: Math.round(1e6 / o.fps) });
      encoder.encode(picture, { keyFrame: i % (o.fps * 2) === 0 });
      picture.close();
      o.onProgress(i + 1, frames);
      // Wait for the encoder when it falls behind, and let the page react to the cancel button
      do {
        await new Promise<void>((resolve) => {
          const ch = new MessageChannel();
          ch.port1.onmessage = () => {
            ch.port1.close();
            resolve();
          };
          ch.port2.postMessage(0);
        });
      } while (encoder.encodeQueueSize > 6 && !failure && !o.signal.aborted);
    }
    await encoder.flush();
    if (failure) throw failure;
    return writer.finish();
  } finally {
    if (encoder.state !== "closed") encoder.close();
    gl.setPixelRatio(before.ratio);
    gl.setSize(before.size.x, before.size.y, false);
    state.setFrameloop(before.loop);
    state.invalidate();
  }
}
