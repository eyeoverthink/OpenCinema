import type { CameraKeyframe3D, WorldObjectSpec } from '../types/opencinema';

function lerp(a: number, b: number, u: number): number {
  return a + (b - a) * u;
}

export function interpolateKeyframes(kfs: CameraKeyframe3D[], localT: number): CameraKeyframe3D {
  if (!kfs || kfs.length === 0) {
    return { t: 0, frame: 0, pos: [0, 1.8, 5.4], target: [0.3, 1.75, -1.2], up: [0, 1, 0], lens_mm: 35, fov_deg: 32.3, roll_deg: 0 };
  }
  if (kfs.length === 1 || localT <= kfs[0].t) return kfs[0];
  const last = kfs[kfs.length - 1];
  if (localT >= last.t) return last;
  for (let i = 0; i < kfs.length - 1; i++) {
    const a = kfs[i];
    const b = kfs[i + 1];
    if (localT >= a.t && localT <= b.t) {
      const u = (localT - a.t) / Math.max(1e-6, b.t - a.t);
      return {
        t: localT,
        frame: Math.round(lerp(a.frame, b.frame, u)),
        pos: [lerp(a.pos[0], b.pos[0], u), lerp(a.pos[1], b.pos[1], u), lerp(a.pos[2], b.pos[2], u)],
        target: [lerp(a.target[0], b.target[0], u), lerp(a.target[1], b.target[1], u), lerp(a.target[2], b.target[2], u)],
        up: [0, 1, 0],
        lens_mm: lerp(a.lens_mm, b.lens_mm, u),
        fov_deg: lerp(a.fov_deg, b.fov_deg, u),
        roll_deg: lerp(a.roll_deg || 0, b.roll_deg || 0, u),
      };
    }
  }
  return last;
}

export function evalObjectPhysics(obj: WorldObjectSpec, idx: number, env: string, tS: number) {
  const isOcean = env === 'deep_ocean';
  const [bx, by, bz] = obj.position;
  const [rx0, ry0, rz0] = obj.rotation || [0, 0, 0];
  const amp = obj.physics?.bob_amplitude ?? (isOcean ? 0.08 : 0);
  const freq = obj.physics?.bob_freq ?? 0.7;

  let y = by + (amp > 0 ? Math.sin(tS * freq + idx * 1.1) * amp : 0);
  let x = bx;
  let rx = rx0;
  let ry = ry0;
  if (isOcean && obj.physics?.dynamic) {
    x += Math.sin(tS * 0.45 + idx * 1.3) * 0.14;
  }
  if (obj.geometry === 'ring') {
    ry += tS * 0.42;
    rx += Math.sin(tS * 0.55) * 0.18;
  }
  return { x, y, z: bz, rx, ry, rz: rz0 };
}
