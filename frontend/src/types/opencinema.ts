export interface WorldSpec {
  environment: 'deep_ocean' | 'scifi_observatory' | 'noir_studio' | 'cyber_rooftop' | 'desert_monolith' | 'gray_asset_stage';
  depth: number;
  volumetric_fog: boolean;
  gravity: number;
  fluid_density: number;
  particle_count: number;
}

export interface MaterialSpec {
  color: string;
  roughness: number;
  metalness: number;
  emissive: string;
  emissive_intensity: number;
}

export interface PhysicsSpec {
  dynamic: boolean;
  mass: number;
  buoyancy: number;
  drag: number;
  restitution: number;
  bob_amplitude: number;
  bob_freq: number;
}

export interface WorldObjectSpec {
  id: string;
  name: string;
  geometry: 'monolith' | 'ring' | 'box' | 'pillar' | 'sphere' | 'submersible';
  position: number[];
  rotation: number[];
  scale: number[];
  material: MaterialSpec;
  physics: PhysicsSpec;
}

export interface CharacterBeatSpec {
  id: string;
  action: string;
  emotion: string;
  position: number[];
  facing_target: string;
}

export interface CharacterSpec {
  id: string;
  name: string;
  role: string;
  voice: string;
  appearance: string;
  wardrobe: string;
  avatar_asset_id?: string | null;
  avatar_url?: string | null;
  sheet_spec: Record<string, unknown>;
  expression_atlas?: { png: string; height_m: number; center_y_m: number } | null;
  base_position: number[];
  scale: number;
}

export interface CameraKeyframe3D {
  t: number;
  frame: number;
  pos: number[];
  target: number[];
  up: number[];
  lens_mm: number;
  fov_deg: number;
  roll_deg: number;
}

export interface CameraSpec {
  lens: number;
  movement: string;
  move_id: string;
  target: string;
  f_stop: number;
  formula: string;
  keyframes_3d: CameraKeyframe3D[];
}

export interface LightingSpec {
  style: string;
  color: string;
  key_intensity: number;
  fill_intensity: number;
  rim_intensity: number;
  ambient_intensity: number;
  kelvin: number;
  key_pos: number[];
  fill_pos: number[];
  rim_pos: number[];
}

export interface SceneSpec {
  id: string;
  scene: string;
  duration: number;
  fps: number;
  start_s: number;
  world: WorldSpec;
  characters: CharacterBeatSpec[];
  camera: CameraSpec;
  lighting: LightingSpec;
  dialogue: string;
  speaker_id: string;
  ambience: string;
  scene_description: string;
  combined_prompt: string;
  expressions?: Record<string, { cypher: string; reference_binding?: {
      schema_version: 'opencinema/cypher-reference/1';
      source_sha256: string;
      trusted_reference?: 'fraymus-pi-cypher12-reference/1' | null;
      source_atlas: 'not-carried';
      source_audio: 'not-carried';
      speech_alignment: 'unverified';
      scope: 'local-reference-only';
    } | null }> ;
  movements?: Record<string, { payload: string; reference_binding?: { reference_id: string; scope: string } | null }>;
  voice_wav?: string | null;
  screen_title?: { brand: string; headline: string; detail: string; action: string } | null;
}

export interface MulticamMarker {
  id: string;
  angle: string;
  name: string;
  framing: string;
  scene_ids: string[];
  start_s: number;
  end_s: number;
  duration_s: number;
  color: string;
}

export interface SfxCue {
  id: string;
  scene_id: string;
  start_s: number;
  end_s: number;
  time_range: string;
  pan: string;
  gain_db: number;
  synth_patch: string;
  kind: string;
  description: string;
}

export interface MovieProject {
  schema_version: 'opencinema/v1';
  project_id: string;
  title: string;
  logline: string;
  fps: number;
  resolution: '720p' | '1080p' | '4k' | '8k';
  grade_preset: 'neutral_rec709' | 'slog3_to_rec709' | 'cool_cinema' | 'warm_film';
  total_duration_s: number;
  characters: CharacterSpec[];
  objects: WorldObjectSpec[];
  scenes: SceneSpec[];
  timeline: {
    multicam_markers?: MulticamMarker[];
    multicam_summary?: Record<string, number>;
    sfx_cues?: { cues: SfxCue[]; mix_and_timing: Record<string, unknown>; sound_character: string };
  };
  validation: {
    valid: boolean;
    score: number;
    errors: Array<{ rule: string; message: string }>;
    warnings: Array<{ rule: string; message: string }>;
    checks: Record<string, string>;
  };
}

export interface CameraVaultMove {
  id: string;
  code: string;
  name: string;
  category: string;
  movement: string;
  default_lens_mm: number;
  energy: number;
}

export interface AgentEvent {
  type: string;
  agent?: string;
  status?: string;
  model?: string;
  summary?: string;
}

export interface HealthInfo {
  ok: boolean;
  version: string;
  ollama: { available: boolean; models: string[]; default_model: string };
  ffmpeg: { available: boolean };
  blender: { available: boolean };
  comfyui: { available: boolean };
  tts_voices: string[];
}
