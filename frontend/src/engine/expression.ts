import * as THREE from 'three';
import type { CharacterSpec } from '../types/opencinema';

const cache = new Map<string, { cell: string; endMs: number }[]>();

export function expressionCell(code: string | undefined, localSeconds: number) {
  if (!code) return 'A1';
  let cues = cache.get(code);
  if (!cues) {
    let endMs = 0;
    cues = code.trim().toUpperCase().split(/(?:\s+|,|->|→)+/).filter(Boolean).map(token => {
      const [cell, duration] = token.split(':');
      endMs += Number(duration || 180);
      return { cell, endMs };
    });
    if (cache.size >= 96) cache.delete(cache.keys().next().value!);
    cache.set(code, cues);
  }
  const timeMs = Math.floor(localSeconds * 1000 + 1e-7);
  return (cues.find(cue => timeMs < cue.endMs) ?? cues.at(-1))?.cell ?? 'A1';
}

export function loadExpressionSprite(atlas: NonNullable<CharacterSpec['expression_atlas']>) {
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d')!;
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  const material = new THREE.SpriteMaterial({ map: texture, transparent: true, alphaTest: .04, fog: false });
  const sprite = new THREE.Sprite(material);
  sprite.position.y = atlas.center_y_m;
  sprite.scale.set(atlas.height_m, atlas.height_m, 1);
  sprite.visible = false;
  const sheet = new Image();
  let cell = 'A1';
  let side = 0;
  function paint() {
    if (!side) return;
    const col = Number(cell[1]) - 1;
    const row = 'ABCD'.indexOf(cell[0]);
    ctx.clearRect(0, 0, side, side);
    ctx.drawImage(sheet, col * side, row * side, side, side, 0, 0, side, side);
    texture.needsUpdate = true;
  }
  sheet.onload = () => {
    side = sheet.width / 4;
    canvas.width = canvas.height = side;
    paint();
    sprite.visible = true;
  };
  sheet.src = atlas.png;
  return {
    sprite,
    ready: () => side > 0,
    sample(next: string) {
      if (next === cell) return;
      cell = next;
      paint();
    },
    dispose() {
      sheet.onload = null;
      material.dispose();
      texture.dispose();
    },
  };
}
