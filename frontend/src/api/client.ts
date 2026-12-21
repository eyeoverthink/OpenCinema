import type { AgentEvent, CameraVaultMove, HealthInfo, MovieProject } from '../types/opencinema';

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  const data = await res.json();
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || data.detail || `HTTP ${res.status}`);
  }
  return data as T;
}

export const api = {
  health: () => jsonFetch<HealthInfo>('/api/health'),
  cameraVault: (category = '', query = '') =>
    jsonFetch<{ count: number; categories: string[]; moves: CameraVaultMove[] }>(
      `/api/camera-vault?category=${encodeURIComponent(category)}&query=${encodeURIComponent(query)}`
    ),
  generate: (payload: {
    prompt: string;
    duration_s: number;
    environment?: string;
    use_ollama: boolean;
    ollama_model?: string;
  }) => jsonFetch<{ project: MovieProject }>('/api/generate', { method: 'POST', body: JSON.stringify(payload) }),
  parseScene: (raw: Record<string, unknown>) =>
    jsonFetch<{ project: MovieProject }>('/api/parse-scene', { method: 'POST', body: JSON.stringify(raw) }),
  updateProject: (project: MovieProject) =>
    jsonFetch<{ project: MovieProject }>(`/api/projects/${project.project_id}`, {
      method: 'PUT',
      body: JSON.stringify(project),
    }),
  inspectScene: (projectId: string, sceneId: string, autoCorrect: boolean) =>
    jsonFetch<{ report: Record<string, unknown> }>(`/api/projects/${projectId}/inspect`, {
      method: 'POST',
      body: JSON.stringify({ scene_id: sceneId, auto_correct: autoCorrect }),
    }),
  renderBackendMp4: (projectId: string, width: number, height: number, maxDurationS: number, enableTts: boolean) =>
    jsonFetch<{ render: { filename: string; download_url: string; srt_url?: string; size_bytes: number; duration_s: number; tts_lines: number } }>(
      `/api/projects/${projectId}/render/mp4`,
      { method: 'POST', body: JSON.stringify({ width, height, max_duration_s: maxDurationS, enable_tts: enableTts }) }
    ),
  startFrameSession: (project: MovieProject, width: number, height: number, fps: number) =>
    jsonFetch<{ session_id: string }>('/api/render/session/start', {
      method: 'POST',
      body: JSON.stringify({ project, width, height, fps }),
    }),
  uploadSessionFrame: (sessionId: string, frameIndex: number, imageBase64: string) =>
    jsonFetch(`/api/render/session/${sessionId}/frame`, {
      method: 'POST',
      body: JSON.stringify({ frame_index: frameIndex, image_base64: imageBase64 }),
    }),
  finishFrameSession: (sessionId: string) =>
    jsonFetch<{ render: { filename: string; download_url: string; size_bytes: number; duration_s: number } }>(
      `/api/render/session/${sessionId}/finish`,
      { method: 'POST' }
    ),
  exportBlender: (projectId: string, resolution = '8k') =>
    jsonFetch<{ filename: string; download_url: string; script: string }>(`/api/projects/${projectId}/export/blender`, {
      method: 'POST',
      body: JSON.stringify({ resolution, engine: 'CYCLES', samples: 128 }),
    }),
  exportComfyUI: (projectId: string) =>
    jsonFetch<{ flux_asset_sheet: Record<string, unknown>; wan_video: Record<string, unknown>; comfyui: { available: boolean } }>(
      `/api/projects/${projectId}/export/comfyui`,
      { method: 'POST' }
    ),
  exportOtio: (projectId: string) =>
    jsonFetch<{ filename: string; download_url: string; otio: Record<string, unknown> }>(`/api/projects/${projectId}/export/otio`, {
      method: 'POST',
    }),
  uploadAsset: async (projectId: string, file: File, characterId = '') => {
    const fd = new FormData();
    fd.append('file', file);
    const res = await fetch(`/api/projects/${projectId}/assets/upload?character_id=${encodeURIComponent(characterId)}`, {
      method: 'POST',
      body: fd,
    });
    const data = await res.json();
    if (!res.ok || data.ok === false) throw new Error(data.error || data.detail || `HTTP ${res.status}`);
    return data.asset as { id: string; url: string; filename: string; kind: string; size_bytes: number };
  },
  sandboxEval: (expression: string, context: Record<string, number>) =>
    jsonFetch<{ result: unknown }>('/api/sandbox/eval', {
      method: 'POST',
      body: JSON.stringify({ expression, context }),
    }),
};

export function connectEventsSocket(onEvent: (evt: AgentEvent) => void): () => void {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const ws = new WebSocket(`${proto}://${location.host}/ws/events`);
  ws.onmessage = (msg) => {
    try {
      onEvent(JSON.parse(String(msg.data)) as AgentEvent);
    } catch {
      // ignore malformed frames
    }
  };
  return () => ws.close();
}
