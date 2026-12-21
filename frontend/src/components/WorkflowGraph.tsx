import React from 'react';

interface Props {
  activeAgent: string;
  doneAgents: Set<string>;
}

const NODES = [
  { id: 'Writer', x: 18, y: 20, label: 'Writer' },
  { id: 'Architect', x: 108, y: 20, label: 'Architect' },
  { id: 'Director', x: 198, y: 20, label: 'Director' },
  { id: 'Animator', x: 18, y: 74, label: 'Animator' },
  { id: 'Sound', x: 108, y: 74, label: 'Sound' },
  { id: 'Critic', x: 198, y: 74, label: 'Critic' },
];

export const WorkflowGraph: React.FC<Props> = ({ activeAgent, doneAgents }) => {
  const fillFor = (id: string) => {
    if (activeAgent === id) return '#0891b2';
    if (doneAgents.has(id)) return '#14532d';
    return '#151e2b';
  };
  const strokeFor = (id: string) => {
    if (activeAgent === id) return '#67e8f9';
    if (doneAgents.has(id)) return '#22c55e';
    return '#334155';
  };

  return (
    <div className="wf-wrap">
      <div className="wf-title">
        <span>AI PRODUCTION CREW</span>
        <span style={{ color: '#22d3ee' }}>{activeAgent ? `● ${activeAgent}` : 'IDLE'}</span>
      </div>
      <svg className="wf-svg" viewBox="0 0 278 118">
        <defs>
          <marker id="arr" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
            <path d="M0,0 L6,3 L0,6 Z" fill="#475569" />
          </marker>
        </defs>
        <line x1="82" y1="36" x2="106" y2="36" stroke="#475569" strokeWidth="1.5" markerEnd="url(#arr)" />
        <line x1="172" y1="36" x2="196" y2="36" stroke="#475569" strokeWidth="1.5" markerEnd="url(#arr)" />
        <path d="M230,52 L230,62 L50,62 L50,72" fill="none" stroke="#475569" strokeWidth="1.5" markerEnd="url(#arr)" />
        <line x1="82" y1="90" x2="106" y2="90" stroke="#475569" strokeWidth="1.5" markerEnd="url(#arr)" />
        <line x1="172" y1="90" x2="196" y2="90" stroke="#475569" strokeWidth="1.5" markerEnd="url(#arr)" />
        {NODES.map((n) => (
          <g key={n.id}>
            <rect x={n.x} y={n.y} width="64" height="32" rx="5" fill={fillFor(n.id)} stroke={strokeFor(n.id)} strokeWidth="1.5" />
            <text x={n.x + 32} y={n.y + 20} textAnchor="middle" fill="#f1f5f9" fontSize="10" fontFamily="ui-monospace, monospace" fontWeight="600">
              {n.label}
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
};
