import React, { useEffect, useMemo, useRef, useState } from 'react';
import { isProjectDigest, projectSnapshot, type RenderReceipt } from '../renderProvenance';
import { RenderExportPanel, type RenderArtifact } from './RenderExportPanel';
import { api } from '../api/client';
import type { CameraVaultMove, MovieProject } from '../types/opencinema';

interface Props {
  project: MovieProject | null;
  selectedIdx: number;
  vaultMoves: CameraVaultMove[];
  vaultCategories: string[];
  onProjectChange: (p: MovieProject) => void;
  onCaptureThreeFrame: (timeS: number, width: number, height: number) => string;
}

export const InspectorPanel: React.FC<Props> = ({
  project,
  selectedIdx,
  vaultMoves,
  vaultCategories,
  onProjectChange,
  onCaptureThreeFrame,
}) => {
  const [tab, setTab] = useState<'scene' | 'lang' | 'critic' | 'render'>('scene');
  const [cat, setCat] = useState('all');
  const [search, setSearch] = useState('');
  const [langText, setLangText] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);

  const [inspectReport, setInspectReport] = useState<Record<string, unknown> | null>(null);
  const [artifact, setArtifact] = useState<RenderArtifact | null>(null);
  const snapshot = useMemo(() => projectSnapshot(project), [project]);
  const openView = useRef({ id: project?.project_id, snapshot });
  openView.current = { id: project?.project_id, snapshot };
  const viewStillMatches = (id: string, key: string) => openView.current.id === id && openView.current.snapshot === key;
  const [exportTruth, setExportTruth] = useState(false);
  const [renderDur, setRenderDur] = useState(10);
  const [sandboxExpr, setSandboxExpr] = useState('sin(t * 2.0) * 0.5 + 1.5');
  const [sandboxOut, setSandboxOut] = useState('');

  const scene = project?.scenes[selectedIdx];

  const includesTitles = project?.scenes.some(s => s.screen_title);
  const includesAtlas = project?.characters.some(c => c.expression_atlas);
  const includesMovement = project?.scenes.some(s => Object.keys(s.movements || {}).length > 0);
  const includesReference = project?.scenes.some(s => Object.values(s.expressions || {}).some(t => t.reference_binding));
  const settings = {maxDuration: renderDur, groundTruth: exportTruth || !!includesReference};
  useEffect(() => {
    if (project) {
      setRenderDur(project.total_duration_s);
      setStatus('');
    }
  }, [project?.project_id]);

  useEffect(() => {
    if (project) setLangText(JSON.stringify(project, null, 2));
  }, [project?.project_id, project?.total_duration_s, project?.scenes.length]);

  const filteredMoves = vaultMoves.filter((m) => {
    if (cat !== 'all' && m.category !== cat) return false;
    const q = search.trim().toLowerCase();
    return !q || m.id.includes(q) || m.name.toLowerCase().includes(q) || m.code.toLowerCase().includes(q);
  });

  const handleApplyMove = async (moveId: string) => {
    if (!project || !scene) return;
    const cloned: MovieProject = structuredClone(project);
    cloned.scenes[selectedIdx].camera.move_id = moveId;
    cloned.scenes[selectedIdx].camera.movement = moveId;
    const resp = await api.updateProject(cloned);
    onProjectChange(resp.project);
  };

  const handleParseLang = async () => {
    setBusy(true);
    try {
      const parsed = JSON.parse(langText);
      const resp = await api.parseScene(parsed);
      onProjectChange(resp.project);
      setStatus(`Parsed & persisted '${resp.project.title}' (${resp.project.scenes.length} scene(s), score ${resp.project.validation.score}/100).`);
    } catch (err) {
      setStatus(`Parse error: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const handleInspect = async (autoCorrect: boolean) => {
    if (!project || !scene) return;
    setBusy(true);
    try {
      const resp = await api.inspectScene(project.project_id, scene.id, autoCorrect);
      setInspectReport(resp.report);
      if (resp.report.project) {
        onProjectChange(resp.report.project as MovieProject);
      }
      setStatus(`Critic inspected ${scene.id}: score ${String(resp.report.score)}/100${autoCorrect ? ' (auto-corrected)' : ''}.`);
    } catch (err) {
      setStatus(`Inspect error: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const handleRenderBackend = async () => {
    if (!project) return;
    setBusy(true);
    setStatus('Rendering shaded 3D + SAPI voice + SFX + SRT via FFmpeg…');
    try {
      const stored = await api.getProject(project.project_id);
      if (!isProjectDigest(stored.project_sha256) || projectSnapshot(stored.project) !== snapshot ||
          !viewStillMatches(project.project_id, snapshot)) {
        throw new Error('Open project differs from saved revision; refresh before exporting.');
      }
      const resp = await api.renderBackendMp4(project.project_id, includesTitles ? 1280 : 640,
        includesTitles ? 720 : 360, renderDur, true, settings.groundTruth, stored.project_sha256);
      const digest = resp.render.project_sha256;
      let serverMatch: RenderReceipt['serverMatch'] = 'unchecked';
      if (digest === stored.project_sha256 && resp.render.project_sha256_scope === 'native-render-input-project') {
        try {
          const latest = await api.getProject(project.project_id);
          serverMatch = latest.project_sha256 === digest ? 'matched' : 'changed';
        } catch { /* A failed recheck cannot verify the receipt. */ }
      }
      const evidence = resp.render.reference_evidence;
      const referenceNotice = includesReference ? (evidence?.status === 'complete-reference-pixel-coverage' ? (evidence.timing?.trusted_reference ? ' Reference: complete pixel coverage; exact reviewed recipe (local rehearsal only).' : ' Reference: complete pixel coverage; general recipe, no canonical provenance.') : ` Reference unverified: ${evidence?.reason || 'no complete receipt'}.`) : '';
      const movementNotice = includesMovement ? ' Root-motion proxy only; scene clearance and skeletal playback unverified.' : '';
      setArtifact({ videoUrl: resp.render.download_url, srtUrl: resp.render.srt_url,
        truthUrl: resp.render.ground_truth_url,
        receipt: { projectId: project.project_id, snapshot, digest, kind: 'native', serverMatch, settings },
        description: `Rendered ${resp.render.filename} (${resp.render.duration_s}s, ${(resp.render.size_bytes / 1024).toFixed(0)} KB, TTS lines: ${resp.render.tts_lines}).${referenceNotice}${movementNotice}` });
      setStatus('');
    } catch (err) {
      setStatus(`Render error: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const handleRenderThree = async () => {
    if (!project) return;
    setBusy(true);
    try {
      const fps = project.fps || 24;
      const dur = Math.min(renderDur, project.total_duration_s);
      const total = Math.max(2, Math.round(dur * fps));
      setStatus(`Starting Three.js WebGL capture (${total} frames)…`);
      const sess = await api.startFrameSession(project, 640, 360, fps);
      for (let i = 0; i < total; i++) {
        if (!viewStillMatches(project.project_id, snapshot)) {
          throw new Error('Project changed during capture; start a new render.');
        }
        const frame = onCaptureThreeFrame(i / fps, 640, 360);
        await api.uploadSessionFrame(sess.session_id, i, frame);
        if (i % 12 === 0) setStatus(`Captured frame ${i + 1}/${total}…`);
      }
      setStatus('Encoding H.264 Rec.709 MP4 via FFmpeg…');
      const done = await api.finishFrameSession(sess.session_id);
      const digest = done.render.project_sha256;
      const serverMatch = digest && digest === sess.project_sha256 &&
        done.render.project_sha256_scope === 'declared-browser-capture-project' ? 'matched' : 'unchecked';
      setArtifact({ videoUrl: done.render.download_url,
        receipt: { projectId: project.project_id, snapshot, digest, kind: 'browser', serverMatch, settings },
        description: `Three.js MP4 ready: ${done.render.filename} (${(done.render.size_bytes / 1024).toFixed(0)} KB).` });
      setStatus('');
    } catch (err) {
      setStatus(`Three.js render error: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const handleSandboxEval = async () => {
    try {
      const r = await api.sandboxEval(sandboxExpr, { t: 1.5, duration: 10 });
      setSandboxOut(`Result: ${JSON.stringify(r.result)}`);
    } catch (err) {
      setSandboxOut(`BLOCKED: ${(err as Error).message}`);
    }
  };

  return (
    <>
      <div className="tabs">
        <button className={`tab ${tab === 'scene' ? 'active' : ''}`} onClick={() => setTab('scene')}>Scene / Cam</button>
        <button className={`tab ${tab === 'lang' ? 'active' : ''}`} onClick={() => setTab('lang')}>Language</button>
        <button className={`tab ${tab === 'critic' ? 'active' : ''}`} onClick={() => setTab('critic')}>Critic</button>
        <button className={`tab ${tab === 'render' ? 'active' : ''}`} onClick={() => setTab('render')}>Render</button>
      </div>

      {tab === 'scene' && scene && (
        <div className="tab-body">
          <div className="card">
            <h4>{scene.id} — {scene.scene}</h4>
            <div className="grid2">
              <label className="lbl">Duration (s)
                <input
                  type="number"
                  value={scene.duration}
                  onChange={async (e) => {
                    if (!project) return;
                    const cl = structuredClone(project);
                    cl.scenes[selectedIdx].duration = Math.max(1, Number(e.target.value) || 4);
                    const r = await api.updateProject(cl);
                    onProjectChange(r.project);
                  }}
                />
              </label>
              <label className="lbl">Lens (mm)
                <input
                  type="number"
                  value={scene.camera.lens}
                  onChange={async (e) => {
                    if (!project) return;
                    const cl = structuredClone(project);
                    cl.scenes[selectedIdx].camera.lens = Math.max(14, Number(e.target.value) || 35);
                    const r = await api.updateProject(cl);
                    onProjectChange(r.project);
                  }}
                />
              </label>
            </div>
            <label className="lbl">Dialogue (SAPI TTS + SRT)
              <input
                type="text"
                value={scene.dialogue}
                onChange={(e) => {
                  if (!project) return;
                  const cl = structuredClone(project);
                  cl.scenes[selectedIdx].dialogue = e.target.value;
                  onProjectChange(cl);
                }}
                onBlur={() => project && api.updateProject(project).then((r) => onProjectChange(r.project))}
              />
            </label>
            <label className="lbl">4-Part Camera Formula
              <textarea rows={3} readOnly value={scene.camera.formula} />
            </label>
          </div>

          <div className="card">
            <h4>46-Move Camera Vault</h4>
            <div className="grid2">
              <select value={cat} onChange={(e) => setCat(e.target.value)}>
                <option value="all">All Categories (46)</option>
                {vaultCategories.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              <input placeholder="Search..." value={search} onChange={(e) => setSearch(e.target.value)} />
            </div>
            <div className="list-scroll">
              {filteredMoves.map((m) => (
                <div
                  key={m.id}
                  className={`vault-row ${scene.camera.move_id === m.id ? 'active' : ''}`}
                  onClick={() => handleApplyMove(m.id)}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>{m.name}</div>
                    <div className="hint">{m.category} · {m.default_lens_mm}mm</div>
                  </div>
                  <span style={{ fontFamily: 'var(--mono)', fontSize: 10, color: '#22d3ee' }}>{m.code}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === 'lang' && (
        <div className="tab-body">
          <div className="card">
            <h4>OpenCinema Movie Language (JSON)</h4>
            <p className="hint">Paste a single-scene shorthand (e.g. Underwater Discovery) or full <code>opencinema/v1</code> project JSON.</p>
            <textarea rows={14} value={langText} onChange={(e) => setLangText(e.target.value)} />
            <div className="grid2">
              <button className="btn btn-primary" disabled={busy} onClick={handleParseLang}>Parse &amp; Load</button>
              <button
                className="btn"
                onClick={() =>
                  setLangText(
                    JSON.stringify(
                      {
                        scene: 'Underwater Discovery',
                        duration: 12,
                        fps: 24,
                        world: { environment: 'deep_ocean', depth: 4000, volumetric_fog: true },
                        characters: [{ id: 'explorer_01', action: 'discover_signal', emotion: 'astonishment' }],
                        camera: { lens: 35, movement: 'slow_dolly_in', target: 'ancient_structure' },
                        lighting: { style: 'cinematic', color: 'deep_blue' },
                        dialogue: "We're not alone down here.",
                      },
                      null,
                      2
                    )
                  )
                }
              >
                Load Shorthand
              </button>
            </div>
          </div>

          <div className="card">
            <h4>AST Code Sandbox Evaluator</h4>
            <input value={sandboxExpr} onChange={(e) => setSandboxExpr(e.target.value)} />
            <button className="btn btn-xs" onClick={handleSandboxEval}>Evaluate Safely</button>
            {sandboxOut && <div className="status-box">{sandboxOut}</div>}
          </div>
        </div>
      )}

      {tab === 'critic' && (
        <div className="tab-body">
          <div className="card">
            <h4>Critic Visual Inspection</h4>
            <div className="grid2">
              <button className="btn btn-primary" disabled={busy} onClick={() => handleInspect(false)}>Inspect Frame</button>
              <button className="btn" disabled={busy} onClick={() => handleInspect(true)}>Auto-Correct</button>
            </div>
            {inspectReport && (
              <>
                <img className="inspect-img" src={String(inspectReport.frame_url)} alt="Inspected Frame" />
                <div className="status-box">
                  Score: {String(inspectReport.score)}/100{'\n'}
                  Metrics: {JSON.stringify(inspectReport.metrics, null, 2)}{'\n'}
                  Issues: {JSON.stringify(inspectReport.issues)}
                </div>
                {Boolean(inspectReport.after) && (
                  <>
                    <div className="hint" style={{ color: '#22c55e' }}>After Auto-Correction:</div>
                    <img className="inspect-img" src={String((inspectReport.after as Record<string, unknown>).frame_url)} alt="Corrected Frame" />
                  </>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {tab === 'render' && (
        <div className="tab-body">
          <div className="card">
            <h4>Local MP4 Export (Rec.709 · -14 LUFS)</h4>
            <label className="lbl">Max Seconds
              <input type="number" value={renderDur} min={2} max={120} onChange={(e) => setRenderDur(Number(e.target.value) || 10)} />
            </label>
            <label className="hint"><input type="checkbox" checked={exportTruth} onChange={e => setExportTruth(e.target.checked)} /> Export renderer ground truth</label>
            <button className="btn btn-primary" disabled={busy} onClick={handleRenderBackend}>Render Native MP4</button>
            {includesMovement && <p className="hint" role="status">Native root-motion proxy only. The live Three.js preview does not play this gait. Current scene clearance is unverified.</p>}
            {!includesTitles && !includesReference && !includesMovement && <button className="btn" disabled={busy} onClick={handleRenderThree}>Render Three.js WebGL → MP4</button>}
            <RenderExportPanel artifact={artifact} projectId={project?.project_id} snapshot={snapshot} settings={settings} />
          </div>

          <div className="card">
            <h4>Engine Adapters</h4>
            <button
              className="btn btn-xs"
              disabled={includesAtlas || includesMovement}
              title={includesAtlas || includesMovement ? 'Use a Fraymus animated GLB for Blender performances' : undefined}
              onClick={async () => {
                if (!project) return;
                const r = await api.exportBlender(project.project_id, '8k');
                setStatus(`Blender 8K script exported: ${r.filename}`);
                window.open(r.download_url, '_blank');
              }}
            >
              Export Blender 8K Cycles (.py)
            </button>
            <button
              className="btn btn-xs"
              onClick={async () => {
                if (!project) return;
                const r = await api.exportComfyUI(project.project_id);
                const blob = new Blob([JSON.stringify(r, null, 2)], { type: 'application/json' });
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = `comfyui_${project.project_id}.json`;
                a.click();
                setStatus(`ComfyUI FLUX/Wan workflows downloaded (live server: ${r.comfyui.available ? 'online' : 'offline'}).`);
              }}
            >
              Export ComfyUI FLUX / Wan JSON
            </button>
            <button
              className="btn btn-xs"
              onClick={async () => {
                if (!project) return;
                const r = await api.exportOtio(project.project_id);
                setStatus(`OTIO timeline exported: ${r.filename}`);
                window.open(r.download_url, '_blank');
              }}
            >
              Export DaVinci Resolve (.otio)
            </button>
          </div>

          {status && <div className="status-box">{status}</div>}
        </div>
      )}
    </>
  );
};
