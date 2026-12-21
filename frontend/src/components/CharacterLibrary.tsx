import React, { useRef } from 'react';
import type { MovieProject } from '../types/opencinema';

interface Props {
  project: MovieProject | null;
  onUploadAvatar: (file: File, charId: string) => void;
}

export const CharacterLibrary: React.FC<Props> = ({ project, onUploadAvatar }) => {
  const inputRef = useRef<HTMLInputElement>(null);
  const targetCharRef = useRef<string>('');

  return (
    <div className="card">
      <h4>Persistent Cast &amp; Avatars</h4>
      <input
        ref={inputRef}
        type="file"
        accept=".glb,.gltf,.obj,.png,.jpg,.jpeg,.webp"
        style={{ display: 'none' }}
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) onUploadAvatar(f, targetCharRef.current);
          e.target.value = '';
        }}
      />
      {project?.characters.map((ch) => (
        <div key={ch.id} className="char-card">
          <div className="char-head">
            <span className="char-name">{ch.name}</span>
            <span className="char-role">{ch.id}</span>
          </div>
          <span className="hint">{ch.role} · {ch.voice}</span>
          {ch.avatar_url && <span className="hint" style={{ color: '#22c55e' }}>✓ Avatar bound: {ch.avatar_asset_id}</span>}
          <button
            className="btn btn-xs"
            onClick={() => {
              targetCharRef.current = ch.id;
              inputRef.current?.click();
            }}
          >
            Import .GLB / Image Avatar
          </button>
        </div>
      ))}
    </div>
  );
};
