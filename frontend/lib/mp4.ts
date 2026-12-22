/** Minimal MP4 writer for one video track of evenly spaced frames (H.264 or VP9). */

const text = (s: string) => Uint8Array.from(s, (c) => c.charCodeAt(0));

function bytes(...parts: (number | Uint8Array)[]): Uint8Array {
  const chunks = parts.map((p) => (typeof p === "number" ? Uint8Array.of(p) : p));
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.length;
  }
  return out;
}

const u16 = (v: number) => Uint8Array.of((v >>> 8) & 255, v & 255);
const u32 = (v: number) => Uint8Array.of((v >>> 24) & 255, (v >>> 16) & 255, (v >>> 8) & 255, v & 255);
const zeros = (n: number) => new Uint8Array(n);

function box(type: string, ...parts: (number | Uint8Array)[]): Uint8Array {
  const body = bytes(...parts);
  return bytes(u32(body.length + 8), text(type), body);
}

/** Box with a version byte and three bytes of flags. */
const full = (type: string, version: number, flags: number, ...parts: (number | Uint8Array)[]) =>
  box(type, u32((version << 24) | flags), ...parts);

const MATRIX = bytes(...[0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000].map(u32));

export class Mp4Writer {
  private chunks: Uint8Array[] = [];
  private keyframes: number[] = [];
  /** Codec settings from the encoder (avcC); VP9 needs none. */
  description: Uint8Array | null = null;

  constructor(
    private readonly width: number,
    private readonly height: number,
    private readonly fps: number,
    private readonly codec: string
  ) {}

  add(data: Uint8Array, key: boolean) {
    this.chunks.push(data);
    if (key) this.keyframes.push(this.chunks.length);
  }

  private sampleEntry(): Uint8Array {
    const h264 = this.codec.startsWith("avc1");
    if (h264 && !this.description) throw new Error("The video encoder gave no H.264 settings.");
    const level = Number(this.codec.split(".")[2] ?? 40);
    const config = h264
      ? box("avcC", this.description!)
      : // Profile 0, 8 bit 4:2:0, BT.709 colours, limited range
        full("vpcC", 1, 0, 0, level, (8 << 4) | (1 << 1), 1, 1, 1, u16(0));
    return box(
      h264 ? "avc1" : "vp09",
      zeros(6), u16(1), zeros(16), u16(this.width), u16(this.height), u32(0x480000), u32(0x480000), u32(0), u16(1),
      zeros(32), u16(24), u16(0xffff),
      config
    );
  }

  finish(): Blob {
    const count = this.chunks.length;
    const [scale, delta] = [this.fps * 1000, 1000];
    const duration = count * delta;
    const ftyp = box("ftyp", text("isom"), u32(0x200), text("isomiso2mp41"));
    const size = this.chunks.reduce((n, c) => n + c.length, 0);
    const mdatHead = bytes(u32(size + 8), text("mdat"));
    const stbl = box(
      "stbl",
      full("stsd", 0, 0, u32(1), this.sampleEntry()),
      full("stts", 0, 0, u32(1), u32(count), u32(delta)),
      full("stss", 0, 0, u32(this.keyframes.length), ...this.keyframes.map(u32)),
      full("stsc", 0, 0, u32(1), u32(1), u32(count), u32(1)),
      full("stsz", 0, 0, u32(0), u32(count), ...this.chunks.map((c) => u32(c.length))),
      full("stco", 0, 0, u32(1), u32(ftyp.length + mdatHead.length))
    );
    const moov = box(
      "moov",
      full("mvhd", 0, 0, u32(0), u32(0), u32(scale), u32(duration), u32(0x10000), u16(0x100), zeros(10), MATRIX, zeros(24), u32(2)),
      box(
        "trak",
        full("tkhd", 0, 3, u32(0), u32(0), u32(1), u32(0), u32(duration), zeros(8), u16(0), u16(0), u16(0), u16(0), MATRIX, u32(this.width << 16), u32(this.height << 16)),
        box(
          "mdia",
          full("mdhd", 0, 0, u32(0), u32(0), u32(scale), u32(duration), u16(0x55c4), u16(0)),
          full("hdlr", 0, 0, u32(0), text("vide"), zeros(12), text("Video"), 0),
          box("minf", full("vmhd", 0, 1, zeros(8)), box("dinf", full("dref", 0, 0, u32(1), full("url ", 0, 1))), stbl)
        )
      )
    );
    return new Blob([ftyp, mdatHead, ...this.chunks, moov] as BlobPart[], { type: "video/mp4" });
  }
}
