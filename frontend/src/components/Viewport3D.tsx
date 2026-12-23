import React, { useEffect, useImperativeHandle, useRef } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { expressionCell, loadExpressionSprite } from '../engine/expression';
import type { MovieProject, SceneSpec } from '../types/opencinema';
import { evalObjectPhysics, interpolateKeyframes } from '../engine/physicsAndCamera';

export type ViewMode = 'director' | 'orbit' | 'b_cam' | 'c_cam' | 'gray_stage';

export interface Viewport3DHandle {
  renderFrameAt: (globalTimeS: number, width: number, height: number) => string;
}

interface Props {
  project: MovieProject | null;
  currentTimeS: number;
  isPlaying: boolean;
  viewMode: ViewMode;
  showGizmos: boolean;
  voiceClock: () => number | undefined;
  onTimeTick: (nextTimeS: number, scene: SceneSpec | null, lensMm: number) => void;
}

const ENV_PALETTES: Record<string, { bg: string; fog: string; floor: string; accent: string; density: number }> = {
  deep_ocean: { bg: '#04111f', fog: '#071d33', floor: '#0a2236', accent: '#22d3ee', density: 0.068 },
  scifi_observatory: { bg: '#0b1322', fog: '#0d1628', floor: '#1d2738', accent: '#38bdf8', density: 0.025 },
  noir_studio: { bg: '#0c0c10', fog: '#0f0f14', floor: '#1e1e24', accent: '#f59e0b', density: 0.032 },
  cyber_rooftop: { bg: '#0c0a1e', fog: '#120e28', floor: '#1f1c36', accent: '#ec4899', density: 0.028 },
  desert_monolith: { bg: '#2b1d14', fog: '#4d3221', floor: '#8f6241', accent: '#fb923c', density: 0.02 },
  gray_asset_stage: { bg: '#777777', fog: '#777777', floor: '#777777', accent: '#e5e7eb', density: 0.0 },
};

export const Viewport3D = React.forwardRef<Viewport3DHandle, Props>(function Viewport3D(
  { project, currentTimeS, isPlaying, viewMode, showGizmos, onTimeTick, voiceClock },
  ref
) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const timeRef = useRef(currentTimeS);
  const playingRef = useRef(isPlaying);
  const modeRef = useRef(viewMode);
  const gizmoRef = useRef(showGizmos);
  const projectRef = useRef(project);
  const onTickRef = useRef(onTimeTick);
  const voiceClockRef = useRef(voiceClock);
  voiceClockRef.current = voiceClock;
  const expressionSprites = useRef(new Map<string, ReturnType<typeof loadExpressionSprite>>());

  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const dirCamRef = useRef<THREE.PerspectiveCamera | null>(null);
  const orbCamRef = useRef<THREE.PerspectiveCamera | null>(null);
  const worldGroupRef = useRef<THREE.Group>(new THREE.Group());
  const objMeshesRef = useRef<Map<string, THREE.Object3D>>(new Map());
  const charMeshesRef = useRef<Map<string, THREE.Object3D>>(new Map());
  const gizmoGroupRef = useRef<THREE.Group>(new THREE.Group());
  const lightGroupRef = useRef<THREE.Group>(new THREE.Group());
  const particlesRef = useRef<THREE.Points | null>(null);

  timeRef.current = currentTimeS;
  playingRef.current = isPlaying;
  modeRef.current = viewMode;
  gizmoRef.current = showGizmos;
  projectRef.current = project;
  onTickRef.current = onTimeTick;

  const getActiveScene = (proj: MovieProject | null, gt: number): SceneSpec | null => {
    if (!proj || !proj.scenes.length) return null;
    for (const s of proj.scenes) {
      if (gt >= s.start_s && gt < s.start_s + s.duration) return s;
    }
    return proj.scenes[proj.scenes.length - 1];
  };

  const applyPoseAndPhysics = (proj: MovieProject | null, gt: number) => {
    const dirCam = dirCamRef.current;
    if (!dirCam || !proj) return { scene: null, lens: 35 };
    const sc = getActiveScene(proj, gt);
    const env = modeRef.current === 'gray_stage' ? 'gray_asset_stage' : sc?.world.environment || 'deep_ocean';

    proj.objects.forEach((obj, idx) => {
      const mesh = objMeshesRef.current.get(obj.id);
      if (!mesh) return;
      const st = evalObjectPhysics(obj, idx, env, gt);
      mesh.position.set(st.x, st.y, st.z);
      mesh.rotation.set(st.rx, st.ry, st.rz);
    });

    proj.characters.forEach((ch, idx) => {
      const cm = charMeshesRef.current.get(ch.id);
      if (!cm) return;
      const bob = Math.sin(gt * (env === 'deep_ocean' ? 1.15 : 1.8) + idx) * (env === 'deep_ocean' ? 0.06 : 0.025);
      cm.position.set(ch.base_position[0], ch.base_position[1] + bob, ch.base_position[2]);
      if (ch.expression_atlas) {
        const take = sc?.expressions?.[ch.id];
        cm.visible = !!take || !!sc?.characters.some(beat => beat.id === ch.id);
        expressionSprites.current.get(ch.id)?.sample(expressionCell(take?.cypher, gt - (sc?.start_s ?? 0)));
      }
    });

    if (particlesRef.current) {
      particlesRef.current.rotation.y = gt * 0.02;
    }

    let lens = 35;
    if (modeRef.current === 'b_cam') {
      dirCam.position.set(-2.4, 1.55, 2.8);
      dirCam.fov = 21;
      dirCam.lookAt(0.3, 1.55, -0.8);
      lens = 55;
    } else if (modeRef.current === 'c_cam') {
      dirCam.position.set(1.65, 1.0, 3.6);
      dirCam.fov = 28;
      dirCam.lookAt(0.2, 1.45, -1.0);
      lens = 40;
    } else if (modeRef.current === 'gray_stage') {
      const a = gt * 0.4;
      dirCam.position.set(Math.sin(a) * 5.0, 1.6, Math.cos(a) * 5.0);
      dirCam.fov = 28;
      dirCam.lookAt(0, 1.35, 0);
      lens = 50;
    } else if (sc) {
      const pose = interpolateKeyframes(sc.camera.keyframes_3d, Math.max(0, gt - sc.start_s));
      dirCam.position.set(pose.pos[0], pose.pos[1], pose.pos[2]);
      dirCam.fov = pose.fov_deg || 35;
      dirCam.lookAt(pose.target[0], pose.target[1], pose.target[2]);
      if (pose.roll_deg) dirCam.rotateZ(THREE.MathUtils.degToRad(pose.roll_deg));
      lens = pose.lens_mm || 35;
    }
    dirCam.updateProjectionMatrix();
    return { scene: sc, lens };
  };

  useImperativeHandle(ref, () => ({
    renderFrameAt(globalTimeS: number, width: number, height: number): string {
      const renderer = rendererRef.current;
      const scene = sceneRef.current;
      const dirCam = dirCamRef.current;
      const canvas = canvasRef.current;
      const proj = projectRef.current;
      if (!renderer || !scene || !dirCam || !canvas || !proj) return '';

      if ([...expressionSprites.current.values()].some(sprite => !sprite.ready())) {
        throw new Error('The expression atlas is still loading or failed to decode.');
      }
      const prevMode = modeRef.current;
      const prevVis = gizmoGroupRef.current.visible;
      modeRef.current = 'director';
      gizmoGroupRef.current.visible = false;

      const wrap = wrapRef.current;
      const rw = wrap ? wrap.clientWidth : 640;
      const rh = wrap ? wrap.clientHeight : 360;

      renderer.setSize(width, height, false);
      dirCam.aspect = width / height;
      applyPoseAndPhysics(proj, globalTimeS);
      renderer.render(scene, dirCam);
      const dataUrl = canvas.toDataURL('image/jpeg', 0.86);

      modeRef.current = prevMode;
      gizmoGroupRef.current.visible = prevVis;
      renderer.setSize(Math.max(300, rw), Math.max(200, rh), false);
      dirCam.aspect = Math.max(300, rw) / Math.max(200, rh);
      dirCam.updateProjectionMatrix();
      return dataUrl;
    },
  }));

  // Initialize Three.js once
  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return;

    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.shadowMap.enabled = true;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    rendererRef.current = renderer;

    const scene = new THREE.Scene();
    sceneRef.current = scene;

    const dirCam = new THREE.PerspectiveCamera(35, 16 / 9, 0.1, 140);
    const orbCam = new THREE.PerspectiveCamera(42, 16 / 9, 0.1, 140);
    orbCam.position.set(7.5, 4.8, 8.2);
    dirCamRef.current = dirCam;
    orbCamRef.current = orbCam;

    const controls = new OrbitControls(orbCam, canvas);
    controls.enableDamping = true;
    controls.target.set(0.2, 1.4, -0.8);

    scene.add(worldGroupRef.current, lightGroupRef.current, gizmoGroupRef.current);

    const resize = () => {
      const w = Math.max(300, wrap.clientWidth);
      const h = Math.max(200, wrap.clientHeight);
      renderer.setSize(w, h, false);
      dirCam.aspect = w / h;
      dirCam.updateProjectionMatrix();
      orbCam.aspect = w / h;
      orbCam.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(wrap);
    resize();

    let last = performance.now();
    let raf = 0;
    const animate = (ts: number) => {
      raf = requestAnimationFrame(animate);
      const dt = Math.min(0.05, Math.max(0, (ts - last) / 1000));
      last = ts;
      const proj = projectRef.current;
      let t = timeRef.current;
      if (playingRef.current && proj) {
        t = voiceClockRef.current() ?? t + dt;
        if (t >= proj.total_duration_s) t = 0;
        timeRef.current = t;
      }
      const { scene: activeSc, lens } = applyPoseAndPhysics(proj, t);
      if (playingRef.current && proj) {
        onTickRef.current(t, activeSc, lens);
      }
      gizmoGroupRef.current.visible = gizmoRef.current && modeRef.current === 'orbit';
      controls.update();
      renderer.render(scene, modeRef.current === 'orbit' ? orbCam : dirCam);
    };
    raf = requestAnimationFrame(animate);

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      controls.dispose();
      renderer.dispose();
    };
  }, []);

  // Rebuild world whenever project or viewMode changes
  useEffect(() => {
    const scene = sceneRef.current;
    if (!scene || !project) return;
    const env = viewMode === 'gray_stage' ? 'gray_asset_stage' : project.scenes[0]?.world.environment || 'deep_ocean';
    const pal = ENV_PALETTES[env] || ENV_PALETTES.deep_ocean;
    const isGray = env === 'gray_asset_stage';

    scene.background = new THREE.Color(pal.bg);
    scene.fog = pal.density > 0 ? new THREE.FogExp2(pal.fog, pal.density) : null;

    const wGroup = worldGroupRef.current;
    wGroup.clear();
    objMeshesRef.current.clear();
    charMeshesRef.current.clear();
    expressionSprites.current.clear();

    // Floor / Seabed
    const floor = new THREE.Mesh(
      new THREE.PlaneGeometry(50, 50),
      new THREE.MeshStandardMaterial({ color: pal.floor, roughness: isGray ? 0.96 : 0.65, metalness: isGray ? 0 : 0.15 })
    );
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = !isGray;
    wGroup.add(floor);

    if (!isGray) {
      const grid = new THREE.GridHelper(28, 28, pal.accent, '#1e3148');
      grid.position.y = 0.01;
      (grid.material as THREE.Material).opacity = 0.3;
      (grid.material as THREE.Material).transparent = true;
      wGroup.add(grid);

      // Persistent Objects
      project.objects.forEach((o) => {
        const mat = new THREE.MeshStandardMaterial({
          color: o.material.color || '#1f2f40',
          roughness: o.material.roughness ?? 0.4,
          metalness: o.material.metalness ?? 0.5,
          emissive: o.material.emissive || '#000000',
          emissiveIntensity: o.material.emissive_intensity ?? 0,
        });
        let mesh: THREE.Object3D;
        if (o.geometry === 'ring') {
          mesh = new THREE.Mesh(new THREE.TorusGeometry(o.scale[0], Math.max(0.06, o.scale[2]), 18, 48), mat);
        } else if (o.geometry === 'sphere') {
          mesh = new THREE.Mesh(new THREE.SphereGeometry(o.scale[0], 24, 20), mat);
        } else {
          mesh = new THREE.Mesh(new THREE.BoxGeometry(o.scale[0], o.scale[1], o.scale[2]), mat);
        }
        mesh.position.set(o.position[0], o.position[1], o.position[2]);
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        wGroup.add(mesh);
        objMeshesRef.current.set(o.id, mesh);
      });

      // Marine snow / atmosphere particles
      const pCount = 240;
      const posArr = new Float32Array(pCount * 3);
      for (let i = 0; i < pCount; i++) {
        posArr[i * 3] = (Math.sin(i * 12.9898) * 43758.5453 % 1) * 14 - 7;
        posArr[i * 3 + 1] = Math.abs(Math.sin(i * 78.233) * 43758.5453 % 1) * 7 + 0.3;
        posArr[i * 3 + 2] = (Math.sin(i * 39.425) * 43758.5453 % 1) * 14 - 7;
      }
      const pGeo = new THREE.BufferGeometry();
      pGeo.setAttribute('position', new THREE.BufferAttribute(posArr, 3));
      const pts = new THREE.Points(
        pGeo,
        new THREE.PointsMaterial({ color: pal.accent, size: env === 'deep_ocean' ? 0.08 : 0.045, transparent: true, opacity: 0.72 })
      );
      particlesRef.current = pts;
      wGroup.add(pts);
    } else {
      const back = new THREE.Mesh(new THREE.PlaneGeometry(36, 18), new THREE.MeshBasicMaterial({ color: '#777777' }));
      back.position.set(0, 9, -4.5);
      wGroup.add(back);
      particlesRef.current = null;
    }

    // Characters (supports GLB/image avatar URL if uploaded!)
    const gltfLoader = new GLTFLoader();
    const texLoader = new THREE.TextureLoader();
    project.characters.forEach((ch) => {
      const grp = new THREE.Group();
      grp.position.set(ch.base_position[0], ch.base_position[1], ch.base_position[2]);
      const addProxy = () => {
        const suit = new THREE.MeshStandardMaterial({ color: '#2b394d', roughness: 0.5, metalness: 0.35 });
        const headMat = new THREE.MeshStandardMaterial({ color: '#cbd5e1', emissive: pal.accent, emissiveIntensity: isGray ? 0 : 0.4 });
        const legs = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.9, 0.18), suit);
        legs.position.y = 0.45;
        const torso = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.56, 0.24), suit);
        torso.position.y = 1.18;
        const head = new THREE.Mesh(new THREE.SphereGeometry(0.15, 20, 16), headMat);
        head.position.y = 1.7;
        grp.add(legs, torso, head);
      };
      if (ch.expression_atlas) {
        const record = loadExpressionSprite(ch.expression_atlas);
        expressionSprites.current.set(ch.id, record);
        grp.add(record.sprite);
      } else if (ch.avatar_url && /\.(glb|gltf)$/i.test(ch.avatar_url)) {
        gltfLoader.load(
          ch.avatar_url,
          (g) => {
            const box = new THREE.Box3().setFromObject(g.scene);
            const sz = box.getSize(new THREE.Vector3());
            g.scene.scale.setScalar(1.75 / Math.max(0.01, sz.y));
            const b2 = new THREE.Box3().setFromObject(g.scene);
            g.scene.position.y -= b2.min.y;
            grp.add(g.scene);
          },
          undefined,
          addProxy
        );
      } else {
        addProxy();
        if (ch.avatar_url) {
          texLoader.load(ch.avatar_url, (tex) => {
            tex.colorSpace = THREE.SRGBColorSpace;
            const card = new THREE.Mesh(new THREE.PlaneGeometry(0.55, 0.65), new THREE.MeshBasicMaterial({ map: tex, side: THREE.DoubleSide }));
            card.position.set(0, 1.56, 0.22);
            grp.add(card);
          });
        }
      }
      wGroup.add(grp);
      charMeshesRef.current.set(ch.id, grp);
    });

    // Lighting
    const lGroup = lightGroupRef.current;
    lGroup.clear();
    const lSpec = project.scenes[0]?.lighting;
    if (isGray) {
      lGroup.add(new THREE.AmbientLight('#f5f5f5', 1.6));
    } else {
      lGroup.add(new THREE.AmbientLight(pal.accent, (lSpec?.ambient_intensity ?? 0.55) * 0.9));
      const key = new THREE.DirectionalLight('#e0f2fe', (lSpec?.key_intensity ?? 3.8) * 0.55);
      key.position.set(...((lSpec?.key_pos || [4.2, 5.2, 4.0]) as [number, number, number]));
      key.castShadow = true;
      lGroup.add(key);
      const fill = new THREE.DirectionalLight(pal.accent, (lSpec?.fill_intensity ?? 1.6) * 0.45);
      fill.position.set(...((lSpec?.fill_pos || [-4.5, 3.0, 3.2]) as [number, number, number]));
      lGroup.add(fill);
      const rim = new THREE.DirectionalLight(pal.accent, (lSpec?.rim_intensity ?? 3.2) * 0.55);
      rim.position.set(...((lSpec?.rim_pos || [-1.2, 4.2, -3.8]) as [number, number, number]));
      lGroup.add(rim);
    }

    // Camera spline gizmos
    const gGroup = gizmoGroupRef.current;
    gGroup.clear();
    project.scenes.forEach((sc, i) => {
      if (sc.camera.keyframes_3d.length < 2) return;
      const pts = sc.camera.keyframes_3d.map((k) => new THREE.Vector3(k.pos[0], k.pos[1], k.pos[2]));
      const geo = new THREE.BufferGeometry().setFromPoints(pts);
      const colors = [0x22d3ee, 0x818cf8, 0x34d399, 0xfbbf24];
      gGroup.add(new THREE.Line(geo, new THREE.LineBasicMaterial({ color: colors[i % colors.length] })));
    });
    gGroup.visible = showGizmos && viewMode === 'orbit';

    applyPoseAndPhysics(project, timeRef.current);
    const sprites = [...expressionSprites.current.values()];
    return () => { for (const sprite of sprites) sprite.dispose(); };
  }, [project, viewMode]);

  return (
    <div ref={wrapRef} className="viewport-box">
      <canvas ref={canvasRef} />
    </div>
  );
});
