import React from 'react';
import type { MovieProject } from '../types/opencinema';

interface Props {
  project: MovieProject | null;
  currentTimeS: number;
  selectedIdx: number;
  onSelectScene: (idx: number, seekS: number) => void;
}

export const Timeline: React.FC<Props> = ({ project, currentTimeS, selectedIdx, onSelectScene }) => {
  const dur = Math.max(0.1, project?.total_duration_s || 1);
  const pct = `${Math.min(100, (currentTimeS / dur) * 100)}%`;

  return (
    <div className="timeline">
      <div className="t-row">
        <div className="t-lbl">V1 SCENES</div>
        <div className="t-lane">
          {project?.scenes.map((sc, idx) => (
            <div
              key={sc.id}
              className={`t-clip ${idx === selectedIdx ? 'active' : ''}`}
              style={{ left: `${(sc.start_s / dur) * 100}%`, width: `${(sc.duration / dur) * 100}%` }}
              onClick={() => onSelectScene(idx, sc.start_s)}
              title={`${sc.id} — ${sc.scene} (${sc.camera.move_id})`}
            >
              {sc.id} · {sc.camera.move_id}
            </div>
          ))}
          <div className="t-head" style={{ left: pct }} />
        </div>
      </div>

      <div className="t-row">
        <div className="t-lbl">DIALOGUE</div>
        <div className="t-lane">
          {project?.scenes
            .filter((s) => s.dialogue)
            .map((sc) => (
              <div
                key={`${sc.id}_d`}
                className="t-dial"
                style={{ left: `${(sc.start_s / dur) * 100}%`, width: `${(sc.duration / dur) * 100}%` }}
                title={sc.dialogue}
              >
                “{sc.dialogue}”
              </div>
            ))}
          <div className="t-head" style={{ left: pct }} />
        </div>
      </div>

      <div className="t-row">
        <div className="t-lbl">B/C CAM</div>
        <div className="t-lane">
          {project?.timeline.multicam_markers?.map((m) => (
            <div
              key={m.id}
              className={`t-mc ${m.angle === 'B' ? 'b' : 'c'}`}
              style={{ left: `${(m.start_s / dur) * 100}%`, width: `${(m.duration_s / dur) * 100}%` }}
              title={`${m.name}: ${m.framing}`}
            >
              {m.angle}-CAM ({m.duration_s}s)
            </div>
          ))}
          <div className="t-head" style={{ left: pct }} />
        </div>
      </div>

      <div className="t-row">
        <div className="t-lbl">A1 SFX</div>
        <div className="t-lane">
          {project?.timeline.sfx_cues?.cues
            .filter((c) => c.kind !== 'ambience')
            .map((c) => (
              <div
                key={c.id}
                className="t-sfx"
                style={{ left: `${(c.start_s / dur) * 100}%`, width: `${Math.max(1.4, ((c.end_s - c.start_s) / dur) * 100)}%` }}
                title={`${c.time_range} ${c.synth_patch} [${c.pan}]`}
              />
            ))}
          <div className="t-head" style={{ left: pct }} />
        </div>
      </div>
    </div>
  );
};
