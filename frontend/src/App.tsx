import React, { useEffect, useRef, useState } from 'react';
import { api, connectEventsSocket } from './api/client';
import { CharacterLibrary } from './components/CharacterLibrary';
import { InspectorPanel } from './components/InspectorPanel';
import { Timeline } from './components/Timeline';
import { Viewport3D, type ViewMode, type Viewport3DHandle } from './components/Viewport3D';
import { WorkflowGraph } from './components/WorkflowGraph';
import type { CameraVaultMove, HealthInfo, MovieProject } from './types/opencinema';

const DEFAULT_PROMPT =
  'Create a science-fiction movie about a civilization discovering an intelligent signal beneath the ocean. Maintain character consistency, realistic lighting, dialogue and cinematic camera movements.';

export function App() {
  const voiceRef = useRef<HTMLAudioElement>(null);
  const [notice, setNotice] = useState('');
  const [importingCypher, setImportingCypher] = useState(false);
  const viewportRef = useRef<Viewport3DHandle>(null);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [project, setProject] = useState<MovieProject | null>(null);
  const [vaultMoves, setVaultMoves] = useState<CameraVaultMove[]>([]);
  const [vaultCats, setVaultCats] = useState<string[]>([]);
  const [prompt, setPrompt] = useState(DEFAULT_PROMPT);
  const [duration, setDuration] = useState(24);
  const [useOllama, setUseOllama] = useState(false);
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [currentTimeS, setCurrentTimeS] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>('director');
  const [showGizmos, setShowGizmos] = useState(true);
  const [hudLens, setHudLens] = useState(35);
  const [activeAgent, setActiveAgent] = useState('');
  const [doneAgents, setDoneAgents] = useState<Set<string>>(new Set());
  const [generating, setGenerating] = useState(false);

  useEffect(() => {
    api.health().then(setHealth).catch(() => {});
    api.cameraVault().then((v) => {
      setVaultMoves(v.moves);
      setVaultCats(v.categories);
    });
    // Initial instant Underwater Discovery scene on load
    const requestedId = new URLSearchParams(location.search).get('project');
    const initial = requestedId
      ? api.getProject(requestedId)
      : api.generate({ prompt: DEFAULT_PROMPT, duration_s: 24, environment: 'deep_ocean', use_ollama: false });
    initial
      .then((r) => setProject(r.project))
      .catch((error: Error) => setNotice(error.message));

    const close = connectEventsSocket((evt) => {
      if (evt.type === 'agent_event' && evt.agent) {
        if (evt.status === 'running') {
          setActiveAgent(evt.agent);
        } else if (evt.status === 'done') {
          setActiveAgent('');
          setDoneAgents((prev) => new Set(prev).add(evt.agent!));
        }
      }
    });
    return close;
  }, []);

  const handleGenerate = async () => {
    setGenerating(true);
    setDoneAgents(new Set());
    try {
      const resp = await api.generate({
        prompt,
        duration_s: duration,
        use_ollama: useOllama,
      });
      setProject(resp.project);
      setSelectedIdx(0);
      setCurrentTimeS(0);
    } finally {
      setGenerating(false);
      setActiveAgent('');
    }
  };

  const handleUploadAvatar = async (file: File, charId: string) => {
    if (!project) return;
    await api.uploadAsset(project.project_id, file, charId);
    const refreshed = await api.parseScene(project as unknown as Record<string, unknown>);
    setProject(refreshed.project);
  };

  const activeScene = project?.scenes.find((s) => currentTimeS >= s.start_s && currentTimeS < s.start_s + s.duration) || project?.scenes[selectedIdx];

  const voiceSrc = activeScene?.voice_wav;
  const voiceStart = activeScene?.start_s ?? 0;
  useEffect(() => {
    const audio = voiceRef.current;
    if (!audio || !voiceSrc) return;
    const playFrom = () => {
      audio.currentTime = Math.max(0, Math.min(audio.duration, currentTimeS - voiceStart));
      if (isPlaying && audio.currentTime < audio.duration) {
        void audio.play().catch(() => { setIsPlaying(false); setNotice('Press Play to start the scene voice.'); });
      }
    };
    if (audio.readyState > 0) playFrom();
    else audio.addEventListener('loadedmetadata', playFrom, { once: true });
    return () => {
      audio.removeEventListener('loadedmetadata', playFrom);
      audio.pause();
    };
  }, [voiceSrc, voiceStart, isPlaying]);

  async function openProject(file?: File) {
    if (!file) return;
    try {
      setNotice('');
      if (file.size > 15_000_000) throw new Error('Choose a project under 15 MB.');
      const result = await api.parseScene(JSON.parse(await file.text()));
      setIsPlaying(false);
      setCurrentTimeS(0);
      setSelectedIdx(0);
      setProject(result.project);
    } catch (error) {
      setNotice((error as Error).message);
    }
  }

  async function importCypher(file?: File) {
    if (!file || !project || importingCypher) return;
    setImportingCypher(true);
    try {
      if (file.size > 1_000_000) throw new Error('Choose a small Cypher project bundle JSON.');
      const result = await api.importCypher(project, 'pi', await file.text());
      const index = result.project.scenes.length - 1;
      setIsPlaying(false);
      setProject(result.project);
      const url = new URL(location.href);
      url.searchParams.set('project', result.project.project_id);
      history.replaceState(null, '', url);
      setSelectedIdx(index);
      setCurrentTimeS(result.project.scenes[index].start_s);
      const t = result.timing;
      const recipe = t.trusted_reference ? " Exact reviewed recipe; local rehearsal only." : " General recipe; no canonical provenance.";
      setNotice(`Imported ${t.cue_count} cues (${t.duration_ms} ms) into a new project copy. ${t.off_grid_boundaries_ms.length} boundaries are off the ${t.fps} fps frame grid; ${t.unsampled_cue_indices.length} cues have no rendered frame sample. Source speech is unverified.${recipe}`);
    } catch (error) {
      setNotice((error as Error).message);
    } finally {
      setImportingCypher(false);
    }
  }
  const hasPiAtlas = !!project?.characters.some(c => c.id === 'pi' && c.expression_atlas);
  const currentReference = Object.values(activeScene?.expressions || {}).find(t => t.reference_binding);
  const currentReferenceTiming = (() => {
    if (!currentReference || !project || !activeScene) return null;
    let ms = Math.round(activeScene.start_s * 1000);
    const boundaries = [ms];
    for (const token of currentReference.cypher.split(' ')) {
      ms += Number(token.split(':')[1]);
      boundaries.push(ms);
    }
    return boundaries.filter(t => t * project.fps % 1000 !== 0).length;
  })();

  function downloadProject() {
    if (!project) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(project, null, 2)], {type:'application/json'}));
    const link = document.createElement('a');
    link.href = url; link.download = project.project_id + '.json'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  return (
    <div className="studio-shell">
      <audio ref={voiceRef} src={voiceSrc || undefined} preload="auto" />
      {notice && <div role="status" className="project-notice">{notice}</div>}
      <header className="topbar">
        <div className="brand">
          <div className="brand-orb" />
          <strong>OpenCinema</strong>
          <span className="badge">v0.1 · opencinema/v1</span>
        </div>
        <label className="btn btn-xs project-open">
          Open project
          <input type="file" aria-label="Open project" accept=".json,application/json"
            onChange={(event) => { void openProject(event.target.files?.[0]); event.target.value = ''; }} />
        </label>
        <div className="health-row">
          <span className={`hpill ${health?.ollama.available ? 'ok' : ''}`}>
            Ollama: {health?.ollama.available ? `${health.ollama.models.length} models` : 'Offline'}
          </span>
          <span className={`hpill ${health?.ffmpeg.available ? 'ok' : ''}`}>
            FFmpeg: {health?.ffmpeg.available ? 'Ready' : 'Missing'}
          </span>
          <span className={`hpill ${health?.blender.available ? 'ok' : ''}`}>
            Blender: {health?.blender.available ? '8K' : 'Optional'}
          </span>
          <span className={`hpill ${health?.comfyui.available ? 'ok' : ''}`}>
            ComfyUI: {health?.comfyui.available ? 'Live' : 'Offline'}
          </span>
          <span className="hpill score">Score: {project?.validation?.score ?? 100}/100</span>
        </div>
      </header>

      <div className="director-bar">
        <input
          type="text"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Describe your movie scene or screenplay..."
        />
        <input
          type="number"
          min={6}
          max={300}
          value={duration}
          onChange={(e) => setDuration(Number(e.target.value) || 24)}
          style={{ width: 72 }}
          title="Duration in seconds"
        />
        <label style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 11, color: '#cbd5e1', whiteSpace: 'nowrap' }}>
          <input type="checkbox" checked={useOllama} onChange={(e) => setUseOllama(e.target.checked)} style={{ width: 'auto' }} />
          Use Ollama
        </label>
        <button className="btn btn-primary" disabled={generating} onClick={handleGenerate}>
          {generating ? 'Crew Working…' : 'Direct Movie'}
        </button>
      </div>

      <div className="studio-body">
        {/* Left Panel: Persistent World & Cast */}
        <aside className="side-panel">
          <CharacterLibrary project={project} onUploadAvatar={handleUploadAvatar} />
          <div className="card cypher-import">
            <h4>Cypher performance</h4>
            <p className="hint">Append a reference rehearsal to a new project copy. Requires the approved Pi atlas.</p>
            <label className={`btn project-open ${!hasPiAtlas || importingCypher ? 'disabled' : ''}`}>
              {importingCypher ? 'Importing…' : 'Import Cypher bundle'}
              <input type="file" aria-label="Import Cypher bundle" accept=".json,application/json"
                     disabled={!hasPiAtlas || importingCypher}
                     onChange={event => { void importCypher(event.target.files?.[0]); event.target.value = ''; }} />
            </label>
            {currentReference && <>
              <p className="hint reference-warning">Local reference only · source atlas and audio absent · speech alignment unverified</p>
              <p className="hint">{currentReferenceTiming} off-grid boundaries at {project?.fps} fps. Original millisecond cues retained.</p>
            </>}
            {project?.scenes.some(s => Object.values(s.expressions || {}).some(t => t.reference_binding)) &&
              <button className="btn" onClick={downloadProject}>Export editable project</button>}
          </div>
          <div className="card">
            <h4>Persistent World Objects</h4>
            {project?.objects.map((o) => (
              <div key={o.id} className="char-card">
                <div className="char-head">
                  <span className="char-name">{o.name}</span>
                  <span className="char-role">{o.geometry}</span>
                </div>
                <span className="hint">
                  pos [{o.position.map((v) => v.toFixed(1)).join(', ')}] · {o.physics.dynamic ? 'physics' : 'static'}
                </span>
              </div>
            ))}
          </div>
        </aside>

        {/* Center: Three.js 3D Viewport + Timeline + Workflow Graph */}
        <main className="center-stage">
          <div className="view-toolbar">
            <div className="btn-group">
              {(['director', 'orbit', 'b_cam', 'c_cam', 'gray_stage'] as ViewMode[]).map((m) => (
                <button key={m} className={`btn btn-xs ${viewMode === m ? 'active' : ''}`} onClick={() => setViewMode(m)}>
                  {m === 'director' ? 'Director' : m === 'orbit' ? 'Orbit' : m === 'b_cam' ? 'B-Cam' : m === 'c_cam' ? 'C-Cam' : '18% Gray'}
                </button>
              ))}
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 11, color: '#94a3b8' }}>
              <input type="checkbox" checked={showGizmos} onChange={(e) => setShowGizmos(e.target.checked)} style={{ width: 'auto' }} />
              Paths
            </label>
          </div>

          {project?.scenes.some(s => Object.keys(s.movements || {}).length > 0) && (
            <div className="preview-limit" role="status">
              <strong>Gait not played here</strong>
              <span>Root-motion gait plays in native renders only. Scene clearance: <strong>Unverified</strong>.</span>
            </div>
          )}
          <div className={`viewport-box${activeScene?.screen_title ? ' commercial-preview' : ''}`}>
            <Viewport3D
              ref={viewportRef}
              project={project}
              currentTimeS={currentTimeS}
              isPlaying={isPlaying}
              viewMode={viewMode}
              showGizmos={showGizmos}
              voiceClock={() => {
                const audio = voiceRef.current;
                return voiceSrc && audio && !audio.paused && !audio.ended ? voiceStart + audio.currentTime : undefined;
              }}
              onTimeTick={(t, _sc, lens) => {
                setCurrentTimeS(t);
                setHudLens(Math.round(lens));
              }}
            />
            {activeScene?.screen_title && (
              <div className="screen-title">
                <small>{activeScene.screen_title.brand}</small>
                <strong>{activeScene.screen_title.headline}</strong>
                <span>{activeScene.screen_title.detail}</span>
                <em>{activeScene.screen_title.action}</em>
              </div>
            )}
            <div className="hud">
              <div className="hud-row">
                <span>{activeScene ? `${activeScene.id} — ${activeScene.scene}` : 'OpenCinema'}</span>
                <span style={{ color: '#22d3ee' }}>
                  {activeScene?.camera.move_id || 'dolly_in'} · {hudLens}mm
                </span>
              </div>
              <div className="hud-row">
                <span>{activeScene?.dialogue ? `“${activeScene.dialogue}”` : activeScene?.world.environment}</span>
                <span>{currentTimeS.toFixed(2)}s / {(project?.total_duration_s || 0).toFixed(2)}s</span>
              </div>
            </div>
          </div>

          <div className="transport">
            <button className="btn btn-xs" onClick={() => setIsPlaying((p) => !p)}>
              {isPlaying ? '⏸ Pause' : '▶ Play'}
            </button>
            <input
              type="range"
              min={0}
              max={project?.total_duration_s || 10}
              step={0.05}
              value={currentTimeS}
              onChange={(e) => {
                setIsPlaying(false);
                setCurrentTimeS(Number(e.target.value));
              }}
            />
            <span className="tc">{currentTimeS.toFixed(2)}s</span>
          </div>

          <div className="bottom-dock">
            <Timeline
              project={project}
              currentTimeS={currentTimeS}
              selectedIdx={selectedIdx}
              onSelectScene={(idx, seekS) => {
                setSelectedIdx(idx);
                setIsPlaying(false);
                setCurrentTimeS(seekS);
              }}
            />
            <WorkflowGraph activeAgent={activeAgent} doneAgents={doneAgents} />
          </div>
        </main>

        {/* Right Panel: Inspector */}
        <aside className="side-panel right-panel">
          <InspectorPanel
            project={project}
            selectedIdx={selectedIdx}
            vaultMoves={vaultMoves}
            vaultCategories={vaultCats}
            onProjectChange={(p) => setProject(p)}
            onCaptureThreeFrame={(t, w, h) => viewportRef.current?.renderFrameAt(t, w, h) || ''}
          />
        </aside>
      </div>
    </div>
  );
}

export default App;
