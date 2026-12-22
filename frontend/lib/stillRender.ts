import * as THREE from "three";
import type { RootState } from "@react-three/fiber";

/** A lit room seen from inside: lamps are spread over its ceiling. Coordinates are scene metres. */
export interface LitRoom {
  polygon: [number, number][];
  ceilingY: number;
  area: number;
}

export interface StillOptions {
  width: number;
  height: number;
  /** Pictures averaged into one. More gives softer shadows and smoother edges. */
  samples: number;
  /** Rooms to light from their ceilings, the room with the camera first. Empty for outside views. */
  rooms: LitRoom[];
  onProgress: (done: number, total: number) => void;
  signal: AbortSignal;
}

/** Evenly spread numbers in 0…1 for sample i. */
function halton(i: number, base: number): number {
  let f = 1;
  let r = 0;
  for (let k = i + 1; k > 0; k = Math.floor(k / base)) {
    f /= base;
    r += f * (k % base);
  }
  return r;
}

function inside(x: number, z: number, poly: [number, number][]): boolean {
  let hit = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, zi] = poly[i];
    const [xj, zj] = poly[j];
    if (zi > z !== zj > z && x < ((xj - xi) * (z - zi)) / (zj - zi) + xi) hit = !hit;
  }
  return hit;
}

function pointInRoom(room: LitRoom, a: number, b: number): [number, number] {
  const xs = room.polygon.map((p) => p[0]);
  const zs = room.polygon.map((p) => p[1]);
  const [x0, x1, z0, z1] = [Math.min(...xs), Math.max(...xs), Math.min(...zs), Math.max(...zs)];
  let last: [number, number] = room.polygon[0];
  for (let k = 0; k < 24; k++) {
    // Kept off the walls, where a lamp would burn a bright spot
    const x = x0 + (x1 - x0) * (0.12 + 0.76 * ((a + k * 0.618034) % 1));
    const z = z0 + (z1 - z0) * (0.12 + 0.76 * ((b + k * 0.754878) % 1));
    last = [x, z];
    if (inside(x, z, room.polygon)) return last;
  }
  return last;
}

/** Lets the page breathe; unlike timers this is not slowed down in a background tab. */
const breathe = () =>
  new Promise<void>((resolve) => {
    const ch = new MessageChannel();
    ch.port1.onmessage = () => {
      ch.port1.close();
      resolve();
    };
    ch.port2.postMessage(0);
  });

const QUAD_VERTEX = `
in vec3 position;
out vec2 vUv;
void main() { vUv = position.xy * 0.5 + 0.5; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

const ADD_FRAGMENT = `
precision highp float;
uniform sampler2D sum;
uniform sampler2D frame;
in vec2 vUv;
out vec4 color;
void main() { color = texture(sum, vUv) + texture(frame, vUv); }`;

// The same filmic curve as the viewport (three.js ACESFilmicToneMapping), then sRGB
const DEVELOP_FRAGMENT = `
precision highp float;
uniform sampler2D sum;
uniform float scale;
uniform float samples;
uniform vec4 paper; // plain background in screen colours, w = 1 where there is one
in vec2 vUv;
out vec4 color;
vec3 fit(vec3 v) { return (v * (v + 0.0245786) - 0.000090537) / (v * (0.983729 * v + 0.4329510) + 0.238081); }
float noise(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))); }
void main() {
  const mat3 toAces = mat3(0.59719, 0.07600, 0.02840, 0.35458, 0.90834, 0.13383, 0.04823, 0.01566, 0.83777);
  const mat3 fromAces = mat3(1.60475, -0.10208, -0.00327, -0.53108, 1.10813, -0.07276, -0.07367, -0.00605, 1.07602);
  vec4 light = texture(sum, vec2(vUv.x, 1.0 - vUv.y));
  // A plain background stays exactly the chosen colour; only what stands in front of it is developed
  float cover = mix(1.0, clamp(light.a / samples, 0.0, 1.0), paper.w);
  vec3 c = light.rgb / max(cover, 0.0001) * scale / 0.6;
  c = clamp(fromAces * fit(toAces * c), 0.0, 1.0);
  c = mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
  c = mix(paper.rgb, c, cover);
  color = vec4(c + (noise(gl_FragCoord.xy) - 0.5) / 255.0, 1.0);
}`;

/**
 * Photograph of the scene as it is set up now. Every sample moves the camera within a pixel and picks
 * another point of the sun, another part of the sky and another lamp on the ceilings, so the average
 * has smooth edges, soft shadows and darker corners.
 */
export async function renderStill(state: RootState, o: StillOptions): Promise<HTMLCanvasElement> {
  const { gl, scene } = state;
  if (!gl.getContext().getExtension("EXT_color_buffer_float")) {
    throw new Error("This browser or graphics card cannot make high-quality images. Use the camera button instead.");
  }
  const limit = gl.capabilities.maxTextureSize;
  if (o.width > limit || o.height > limit) throw new Error(`The graphics card allows images up to ${limit} pixels wide.`);

  const camera = state.camera.clone() as THREE.PerspectiveCamera | THREE.OrthographicCamera;
  state.camera.updateMatrixWorld();
  camera.position.setFromMatrixPosition(state.camera.matrixWorld);
  camera.quaternion.setFromRotationMatrix(state.camera.matrixWorld);
  if (camera instanceof THREE.PerspectiveCamera) camera.aspect = o.width / o.height;
  else {
    const half = ((camera.top - camera.bottom) / 2) * (o.width / o.height);
    camera.left = -half;
    camera.right = half;
  }

  const ambient: THREE.Light[] = [];
  let sun: THREE.DirectionalLight | null = null;
  scene.traverse((obj) => {
    if (obj instanceof THREE.AmbientLight || obj instanceof THREE.HemisphereLight) ambient.push(obj);
    else if (obj instanceof THREE.DirectionalLight && obj.castShadow) sun = obj;
  });
  if (!sun) throw new Error("The scene has no sun to light it.");
  const sunLight = sun as THREE.DirectionalLight;
  const indoors = o.rooms.length > 0;
  const before = {
    loop: state.frameloop,
    ambient: ambient.map((l) => l.intensity),
    sun: { position: sunLight.position.clone(), intensity: sunLight.intensity },
    environment: scene.environmentIntensity,
    background: scene.backgroundIntensity,
    backdrop: scene.background,
    target: gl.getRenderTarget(),
    autoClear: gl.autoClear,
  };
  // How bright the day is, from the lighting preset or the sun study
  const day = Math.min(1.2, (before.ambient[0] ?? 0.45) / 0.45);

  const sky = new THREE.DirectionalLight("#d6e6ff", 0);
  sky.castShadow = true;
  sky.shadow.mapSize.set(1024, 1024);
  sky.shadow.bias = -0.0006;
  sky.shadow.normalBias = 0.03;
  const [from, to] = [sunLight.shadow.camera, sky.shadow.camera];
  Object.assign(to, { left: from.left, right: from.right, top: from.top, bottom: from.bottom, near: from.near, far: from.far });
  to.updateProjectionMatrix();
  // Lamps shine down from the ceiling, which is lit in turn by what the floor throws back
  const lamp = new THREE.SpotLight("#fff0dc", 0, 0, 1.36, 0.7, 2);
  lamp.castShadow = true;
  lamp.shadow.mapSize.set(2048, 2048);
  lamp.shadow.bias = -0.0008;
  lamp.shadow.normalBias = 0.03;
  lamp.shadow.camera.near = 0.03;
  const bounce = new THREE.HemisphereLight("#000000", "#ffeeda", 0);

  const frame = new THREE.WebGLRenderTarget(o.width, o.height, { type: THREE.HalfFloatType });
  const floats = { type: THREE.FloatType, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, depthBuffer: false } as const;
  let sum = new THREE.WebGLRenderTarget(o.width, o.height, floats);
  let next = new THREE.WebGLRenderTarget(o.width, o.height, floats);
  const quadGeometry = new THREE.BufferGeometry();
  quadGeometry.setAttribute("position", new THREE.Float32BufferAttribute([-1, -1, 0, 3, -1, 0, -1, 3, 0], 3));
  const pass = (fragmentShader: string, uniforms: Record<string, THREE.IUniform>) =>
    new THREE.RawShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: QUAD_VERTEX, fragmentShader, uniforms, depthTest: false, depthWrite: false });
  const add = pass(ADD_FRAGMENT, { sum: { value: null }, frame: { value: null } });
  const develop = pass(DEVELOP_FRAGMENT, {
    sum: { value: null },
    scale: { value: 1 },
    samples: { value: o.samples },
    paper: { value: new THREE.Vector4() },
  });
  if (scene.background instanceof THREE.Color) {
    const { r, g, b } = scene.background.clone().convertLinearToSRGB();
    develop.uniforms.paper.value.set(r, g, b, 1);
  }
  const quad = new THREE.Mesh(quadGeometry, add);
  quad.frustumCulled = false;
  const flat = new THREE.Scene();
  flat.add(quad);
  const flatCamera = new THREE.Camera();

  state.setFrameloop("never");
  try {
    scene.add(sky);
    if (indoors) {
      scene.add(lamp, lamp.target, bounce);
      bounce.intensity = 1.5;
    }
    // Light that has bounced around; the sky and the lamps bring the rest, with shadows
    ambient.forEach((l, i) => (l.intensity = before.ambient[i] * (indoors ? 0.6 : 0.16)));
    scene.environmentIntensity = before.environment * (indoors ? 0.5 : 0.32);
    scene.backgroundIntensity = 1.35;
    if (scene.background instanceof THREE.Color) scene.background = null;
    const distance = before.sun.position.length();
    const toSun = before.sun.position.clone().normalize();
    const across = new THREE.Vector3(0, 1, 0).cross(toSun);
    if (across.lengthSq() < 1e-6) across.set(1, 0, 0);
    across.normalize();
    const along = toSun.clone().cross(across);
    const [home, ...others] = o.rooms;
    const otherArea = others.reduce((s, r) => s + r.area, 0);

    gl.setRenderTarget(sum);
    gl.setClearColor(0x000000, 0);
    gl.clear();
    for (let i = 0; i < o.samples; i++) {
      if (o.signal.aborted) throw new DOMException("Cancelled", "AbortError");
      camera.setViewOffset(o.width, o.height, halton(i, 2) - 0.5, halton(i, 3) - 0.5, o.width, o.height);
      camera.updateMatrixWorld();

      // A point on the sun's disc, drawn a little larger than life for softer edges
      const [r, a] = [0.011 * Math.sqrt(halton(i, 5)), 2 * Math.PI * halton(i, 7)];
      sunLight.position
        .copy(toSun)
        .addScaledVector(across, r * Math.cos(a))
        .addScaledVector(along, r * Math.sin(a))
        .multiplyScalar(distance);
      sunLight.intensity = before.sun.intensity * 1.9;

      // A direction from anywhere in the sky
      const y = Math.max(0.04, halton(i, 11));
      const turn = 2 * Math.PI * halton(i, 13);
      const flatR = Math.sqrt(1 - y * y);
      sky.position.set(flatR * Math.cos(turn), y, flatR * Math.sin(turn)).multiplyScalar(distance);
      sky.intensity = 1.45 * day;

      if (home) {
        // Half of the samples light the room with the camera, the others the rest of the storey
        const own = others.length === 0 || i % 2 === 0;
        let room = home;
        let share = others.length === 0 ? 1 : 0.5;
        if (!own) {
          let pick = halton(i >> 1, 3) * otherArea;
          room = others.find((q) => (pick -= q.area) <= 0) ?? others[others.length - 1];
          share = (0.5 * room.area) / otherArea;
        }
        const [x, z] = pointInRoom(room, halton(i, 17), halton(i, 19));
        lamp.position.set(x, room.ceilingY - 0.02, z);
        lamp.target.position.set(x, room.ceilingY - 3, z);
        lamp.target.updateMatrixWorld();
        lamp.intensity = (0.75 * Math.max(6, Math.min(40, room.area))) / share;
      }

      gl.autoClear = true;
      gl.setRenderTarget(frame);
      gl.render(scene, camera);
      add.uniforms.sum.value = sum.texture;
      add.uniforms.frame.value = frame.texture;
      quad.material = add;
      gl.setRenderTarget(next);
      gl.render(flat, flatCamera);
      [sum, next] = [next, sum];
      gl.getContext().finish();
      o.onProgress(i + 1, o.samples);
      await breathe();
    }

    develop.uniforms.sum.value = sum.texture;
    develop.uniforms.scale.value = (indoors ? 1.12 : 1) / o.samples;
    quad.material = develop;
    const out = new THREE.WebGLRenderTarget(o.width, o.height, { depthBuffer: false });
    gl.setRenderTarget(out);
    gl.render(flat, flatCamera);
    const pixels = new Uint8ClampedArray(o.width * o.height * 4);
    gl.readRenderTargetPixels(out, 0, 0, o.width, o.height, pixels);
    out.dispose();
    const canvas = document.createElement("canvas");
    canvas.width = o.width;
    canvas.height = o.height;
    canvas.getContext("2d")!.putImageData(new ImageData(pixels, o.width, o.height), 0, 0);
    return canvas;
  } finally {
    scene.remove(sky, lamp, lamp.target, bounce);
    bounce.dispose();
    sky.dispose();
    lamp.dispose();
    ambient.forEach((l, i) => (l.intensity = before.ambient[i]));
    sunLight.position.copy(before.sun.position);
    sunLight.intensity = before.sun.intensity;
    scene.environmentIntensity = before.environment;
    scene.backgroundIntensity = before.background;
    scene.background = before.backdrop;
    gl.setRenderTarget(before.target);
    gl.autoClear = before.autoClear;
    for (const t of [frame, sum, next]) t.dispose();
    for (const m of [add, develop]) m.dispose();
    quadGeometry.dispose();
    state.setFrameloop(before.loop);
    state.invalidate();
  }
}
