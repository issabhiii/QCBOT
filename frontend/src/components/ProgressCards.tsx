import type { ScanProgress } from '../types';

const SECTIONS: { key: keyof ScanProgress; label: string }[] = [
  { key: 'repository_analysis', label: 'Repository Analysis' },
  { key: 'exploration', label: 'Exploration' },
  { key: 'accessibility', label: 'Accessibility' },
  { key: 'layout', label: 'Layout' },
  { key: 'responsive', label: 'Responsive' },
  { key: 'network', label: 'Network' },
  { key: 'security', label: 'Security' },
  { key: 'performance', label: 'Performance' },
  { key: 'interaction_testing', label: 'Interaction Testing' },
  { key: 'reporting', label: 'Reporting' },
];

interface Props {
  progress: ScanProgress;
}

export function ProgressCards({ progress }: Props) {
  return (
    <div className="progress-bar-row">
      {SECTIONS.map(({ key, label }) => (
        <div key={key} className={`progress-card status-${progress[key] || 'pending'}`}>
          <span className="progress-label">{label}</span>
          <span className="progress-state">{progress[key] || 'pending'}</span>
        </div>
      ))}
    </div>
  );
}
