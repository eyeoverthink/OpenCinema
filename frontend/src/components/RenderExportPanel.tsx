import React from 'react';
import { renderStatus, type RenderReceipt, type RenderSettings } from '../renderProvenance';

export interface RenderArtifact {
  videoUrl: string;
  srtUrl?: string;
  truthUrl?: string;
  receipt: RenderReceipt;
  description: string;
}

export function RenderExportPanel({artifact, projectId, snapshot, settings}: {
  artifact: RenderArtifact | null; projectId?: string; snapshot: string; settings: RenderSettings;
}) {
  if (!artifact) return null;
  const freshness = renderStatus(artifact.receipt, projectId, snapshot, settings);
  if (!freshness) return null;
  const prefix = freshness.previous ? 'Download previous' : 'Download';
  return <section aria-label={freshness.label}>
    <p className={'render-revision' + (freshness.previous ? ' previous' : '')} role="status">{freshness.label}</p>
    <video className="preview-vid" src={artifact.videoUrl} controls playsInline aria-label={freshness.previous ? 'Previous rendered video' : 'Rendered video'} />
    <div className="grid2">
      <a className="btn btn-xs" href={artifact.videoUrl} download>{prefix} MP4</a>
      {artifact.srtUrl && <a className="btn btn-xs" href={artifact.srtUrl} download>{prefix} SRT</a>}
      {artifact.truthUrl && <a className="btn btn-xs" href={artifact.truthUrl} download>{prefix} ground truth</a>}
    </div>
    <div className="status-box">{artifact.description}</div>
  </section>;
}
