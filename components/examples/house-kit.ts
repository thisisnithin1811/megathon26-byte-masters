// Builds every EPC property type from ONE house model ("House" by Quaternius, CC0, public/models/house/).
//
// The model is a two-storey clapboard house with a front gable, a porch, an attic window and a side dormer.
// Its triangles are clipped at two horizontal planes into: the ground floor (with the porch), a first-floor
// band (pure wall plus one row of windows) and the roof. Re-assembling those pieces gives:
//   bungalow       ground floor + roof (the first-floor band is removed)
//   detached       the house as modelled
//   semi_detached  two houses, the second mirrored, sharing a party wall (no windows on it)
//   terraced       a row of four, alternately mirrored
//   flat           a three-storey block of two mirrored halves: one full storey stacked, porch only at ground level
// The one grey material is split by geometry into roof (sloped, above the eaves), window trim and base, so
// walls and roofs can take UK era colours (red brick + slate, render + clay tile, buff brick + concrete tile).
import * as THREE from "three";

export type Part = "siding" | "trim" | "roof" | "base" | "glass" | "wood";
export type Kit = Record<Part, Float32Array>; // 9 floats per triangle, world space, model units
export const PARTS: Part[] = ["siding", "trim", "roof", "base", "glass", "wood"];

// Measured on the model (units; the house is ~2.56 wide and ~3.17 tall).
export const UNIT_W = 2.56;          // width including side trims: party walls touch at this spacing
const EAVE = 1.62;                   // roof starts here
const BUNG_A = 1.165, BAND_B = 1.621; // bungalow: remove [1.165, 1.621] (first-floor windows), all wall
const FLAT_A = 0.79;                 // flats: stack [0.79, 1.621], one full storey (0.831)
export const STOREY = BAND_B - FLAT_A;
const PORCH_Z = 1.37;                // in front of the front wall
const SCALE = 2.45;                  // model units -> metres (a 2.5 m storey)
export { SCALE as HOUSE_SCALE };

const MAT_PART: Record<string, Part | "grey"> = { White: "siding", DarkGrey: "glass", Brown: "wood", Grey: "grey" };

function pushTri(out: number[], a: THREE.Vector3, b: THREE.Vector3, c: THREE.Vector3) {
  out.push(a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z);
}

/** Triangles of the loaded scene, per part, in world space. */
export function extractKit(scene: THREE.Object3D): Kit {
  scene.updateMatrixWorld(true);
  const by: Record<string, number[]> = { siding: [], glass: [], wood: [], grey: [] };
  const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
  scene.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (!mesh.isMesh) return;
    const g = mesh.geometry;
    const pos = g.getAttribute("position");
    const idx = g.getIndex();
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    const groups = g.groups.length ? g.groups : [{ start: 0, count: idx ? idx.count : pos.count, materialIndex: 0 }];
    for (const grp of groups) {
      const part = MAT_PART[mats[grp.materialIndex ?? 0]?.name ?? ""] ?? "grey";
      const out = by[part];
      for (let i = grp.start; i < grp.start + grp.count; i += 3) {
        const i0 = idx ? idx.getX(i) : i, i1 = idx ? idx.getX(i + 1) : i + 1, i2 = idx ? idx.getX(i + 2) : i + 2;
        a.fromBufferAttribute(pos, i0).applyMatrix4(mesh.matrixWorld);
        b.fromBufferAttribute(pos, i1).applyMatrix4(mesh.matrixWorld);
        c.fromBufferAttribute(pos, i2).applyMatrix4(mesh.matrixWorld);
        pushTri(out, a, b, c);
      }
    }
  });
  const grey = classifyGrey(new Float32Array(by.grey));
  return {
    siding: new Float32Array(by.siding), glass: new Float32Array(by.glass), wood: new Float32Array(by.wood),
    trim: grey.trim, roof: grey.roof, base: grey.base,
  };
}

function triInfo(t: Float32Array, i: number) {
  const o = i * 9;
  const ux = t[o + 3] - t[o], uy = t[o + 4] - t[o + 1], uz = t[o + 5] - t[o + 2];
  const vx = t[o + 6] - t[o], vy = t[o + 7] - t[o + 1], vz = t[o + 8] - t[o + 2];
  let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
  const area = Math.hypot(nx, ny, nz) || 1e-12;
  nx /= area; ny /= area; nz /= area;
  const cx = (t[o] + t[o + 3] + t[o + 6]) / 3, cy = (t[o + 1] + t[o + 4] + t[o + 7]) / 3, cz = (t[o + 2] + t[o + 5] + t[o + 8]) / 3;
  return { nx, ny, nz, area, cx, cy, cz };
}

/** Grey = roof tiles, gables' wall planes, window trims and the plinth: separate them by geometry. */
function classifyGrey(t: Float32Array): { trim: Float32Array; roof: Float32Array; base: Float32Array } {
  const n = t.length / 9;
  const info = Array.from({ length: n }, (_, i) => triInfo(t, i));
  // big vertical planes below the eaves are walls; vertical faces on them above the eaves are gable walls
  const planes: { axis: "x" | "z"; off: number }[] = [];
  for (const axis of ["x", "z"] as const) {
    const acc = new Map<number, number>();
    let tot = 0;
    for (const f of info) {
      const nn = axis === "x" ? f.nx : f.nz, cc = axis === "x" ? f.cx : f.cz;
      if (Math.abs(f.ny) < 0.25 && Math.abs(nn) > 0.9 && f.cy < EAVE && f.cy > 0.3) {
        const key = Math.round(cc * Math.sign(nn) * 100) / 100;
        acc.set(key, (acc.get(key) ?? 0) + f.area);
        tot += f.area;
      }
    }
    for (const [off, ar] of acc) if (ar > 0.03 * tot) planes.push({ axis, off });
  }
  const trim: number[] = [], roof: number[] = [], base: number[] = [];
  info.forEach((f, i) => {
    const vertical = Math.abs(f.ny) < 0.25;
    const onPlane = vertical && planes.some((p) => {
      const nn = p.axis === "x" ? f.nx : f.nz, cc = p.axis === "x" ? f.cx : f.cz;
      return Math.abs(nn) > 0.9 && Math.abs(cc * Math.sign(nn) - p.off) < 0.03;
    });
    let part: "trim" | "roof" | "base" = f.cy < EAVE || onPlane ? "trim" : "roof";
    if (f.cy < 0.16) part = "base";
    if (f.cy < EAVE && f.cz > PORCH_Z && Math.abs(f.ny) > 0.25 && f.cy > 0.6) part = "roof"; // porch roof
    if (Math.abs(f.ny) > 0.9 && f.cy < 0.4) part = "base"; // porch deck, steps, plinth top
    const out = part === "trim" ? trim : part === "roof" ? roof : base;
    for (let k = 0; k < 9; k++) out.push(t[i * 9 + k]);
  });
  return { trim: new Float32Array(trim), roof: new Float32Array(roof), base: new Float32Array(base) };
}

/** Keep the part of each triangle below (or above) the plane Y = y. */
function clip(t: Float32Array, y: number, keepBelow: boolean): Float32Array {
  const out: number[] = [];
  const P = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
  const poly: THREE.Vector3[] = [];
  for (let i = 0; i < t.length; i += 9) {
    for (let k = 0; k < 3; k++) P[k].set(t[i + 3 * k], t[i + 3 * k + 1], t[i + 3 * k + 2]);
    const d = P.map((p) => (p.y - y) * (keepBelow ? 1 : -1));
    const ins = d.map((v) => v <= 0);
    if (ins.every(Boolean)) { for (let k = 0; k < 9; k++) out.push(t[i + k]); continue; }
    if (!ins.some(Boolean)) continue;
    poly.length = 0;
    for (let k = 0; k < 3; k++) {
      const p = P[k], q = P[(k + 1) % 3], dp = d[k], dq = d[(k + 1) % 3];
      if (dp <= 0) poly.push(p.clone());
      if ((dp <= 0) !== (dq <= 0)) poly.push(p.clone().lerp(q, dp / (dp - dq)));
    }
    for (let k = 1; k < poly.length - 1; k++) pushTri(out, poly[0], poly[k], poly[k + 1]);
  }
  return new Float32Array(out);
}

function filter(t: Float32Array, keep: (f: ReturnType<typeof triInfo>) => boolean): Float32Array {
  const out: number[] = [];
  for (let i = 0; i < t.length / 9; i++) if (keep(triInfo(t, i))) for (let k = 0; k < 9; k++) out.push(t[i * 9 + k]);
  return new Float32Array(out);
}

function moved(t: Float32Array, dy: number): Float32Array {
  const out = new Float32Array(t);
  for (let i = 1; i < out.length; i += 3) out[i] += dy;
  return out;
}

function concat(list: Float32Array[]): Float32Array {
  const out = new Float32Array(list.reduce((s, a) => s + a.length, 0));
  let o = 0;
  for (const a of list) { out.set(a, o); o += a.length; }
  return out;
}

const isPorch = (f: ReturnType<typeof triInfo>) => f.cz > PORCH_Z || (f.cz > 1.25 && Math.abs(f.ny) > 0.2 && f.cy < 1.17);

/** One building of `storeys` (1 = bungalow, 2 = as modelled, 3+ = flats). `party` = side (+1 / -1) with a
 * neighbour: window glass and trim on that wall are removed, as on a real party wall. */
export function buildUnit(kit: Kit, storeys: number, party: 1 | -1 | 0 = 0): Kit {
  const out = {} as Kit;
  for (const part of PARTS) {
    const t = kit[part];
    let pieces: Float32Array[];
    if (storeys <= 1) {
      pieces = [clip(t, BUNG_A, true), moved(clip(t, BAND_B, false), -(BAND_B - BUNG_A))];
    } else if (storeys === 2) {
      pieces = [t];
    } else {
      const g = clip(t, FLAT_A, true);
      const rest = clip(t, FLAT_A, false);
      const band = clip(rest, BAND_B, true);
      const roof = clip(rest, BAND_B, false);
      const upper = filter(band, (f) => !isPorch(f));
      pieces = [g, band];
      for (let s = 1; s < storeys - 1; s++) pieces.push(moved(upper, s * STOREY));
      pieces.push(moved(roof, (storeys - 2) * STOREY));
    }
    let all = concat(pieces);
    if (party && (part === "glass" || part === "trim")) {
      all = filter(all, (f) => !(Math.sign(f.cx) === party && Math.abs(f.cx) > 1.15 && f.cy > 0.2));
    }
    out[part] = all;
  }
  return out;
}

/** Geometry for one part: optionally mirrored in X (winding flipped so normals stay outward), shifted in X. */
export function partGeometry(t: Float32Array, mirror: boolean, dx: number): THREE.BufferGeometry {
  const a = new Float32Array(t.length);
  for (let i = 0; i < t.length; i += 9) {
    const order = mirror ? [0, 2, 1] : [0, 1, 2];
    order.forEach((src, dst) => {
      a[i + dst * 3] = (mirror ? -t[i + src * 3] : t[i + src * 3]) + dx;
      a[i + dst * 3 + 1] = t[i + src * 3 + 1];
      a[i + dst * 3 + 2] = t[i + src * 3 + 2];
    });
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(a, 3));
  g.computeVertexNormals();
  g.computeBoundingBox();
  return g;
}

/** Where solar panels go: the front gable's left roof slope (eave x -0.93, y 1.93; ridge x 0, y 3.07), behind
 * the dormer (z 0.4-0.76), in front of it. Returns panel centres and the slope normal in unit coordinates (before mirroring). */
export function solarSpots(roofDy: number): { centres: THREE.Vector3[]; normal: THREE.Vector3; along: THREE.Vector3 } {
  const eave = new THREE.Vector3(-0.93, 1.93 + roofDy, 0), ridge = new THREE.Vector3(0, 3.07 + roofDy, 0);
  const up = ridge.clone().sub(eave).normalize();              // up the slope
  const normal = new THREE.Vector3(-up.y, up.x, 0).normalize(); // outward (faces -x and up)
  const centres: THREE.Vector3[] = [];
  for (const f of [0.3, 0.62]) {
    for (const z of [0.93, 1.28]) {
      centres.push(eave.clone().lerp(ridge, f).setZ(z).add(normal.clone().multiplyScalar(0.12)));
    }
  }
  return { centres, normal, along: up };
}
