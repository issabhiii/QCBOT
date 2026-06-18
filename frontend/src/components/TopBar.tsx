interface TopBarProps {
  mode: 'url' | 'github';
  target: string;
  specialTests: string;
  status: string;
  reportId: string | null;
  running: boolean;
  stats: { raw: number; unique: number; suppressed: number; objective: number };
  onModeChange: (m: 'url' | 'github') => void;
  onTargetChange: (t: string) => void;
  onSpecialTestsChange: (t: string) => void;
  onRun: () => void;
}

export function TopBar({
  mode,
  target,
  specialTests,
  status,
  reportId,
  running,
  stats,
  onModeChange,
  onTargetChange,
  onSpecialTestsChange,
  onRun,
}: TopBarProps) {
  return (
    <header className="topbar">
      <div className="topbar-brand">
        <span className="logo">QA</span>
        <div>
          <h1>Autonomous Digital QC Agent</h1>
          <p className="subtitle">High-trust reporting — objective, evidence-backed issues only</p>
        </div>
      </div>

      <div className="topbar-controls">
        <div className="mode-toggle">
          <button
            type="button"
            className={mode === 'url' ? 'active' : ''}
            onClick={() => onModeChange('url')}
          >
            URL
          </button>
          <button
            type="button"
            className={mode === 'github' ? 'active' : ''}
            onClick={() => onModeChange('github')}
          >
            GitHub
          </button>
        </div>
        <input
          className="target-input"
          value={target}
          onChange={(e) => onTargetChange(e.target.value)}
          placeholder={mode === 'url' ? 'https://example.com' : 'https://github.com/org/repo'}
        />
        {mode === 'url' && (
          <input
            className="special-tests-input"
            value={specialTests}
            onChange={(e) => onSpecialTestsChange(e.target.value)}
            placeholder="Special tests (comma-separated plain English)"
            title="Example: from the home page, find the business page and check if it works"
          />
        )}
        <button type="button" className="btn-primary" onClick={onRun} disabled={running}>
          {running ? 'Scanning…' : 'Run QA Test'}
        </button>
        <span className={`status-badge status-${status}`}>{status}</span>
      </div>

      <div className="topbar-meta">
        {(stats.objective > 0 || stats.raw > 0) && (
          <span className="meta-pill meta-pill-primary">
            {stats.objective} Objective Issue{stats.objective === 1 ? '' : 's'}
          </span>
        )}
        {stats.raw > 0 && (
          <span className="meta-pill">
            {stats.raw} Raw Observation{stats.raw === 1 ? '' : 's'}
          </span>
        )}
        {stats.suppressed > 0 && (
          <span className="meta-pill muted-pill">{stats.suppressed} suppressed</span>
        )}
        {reportId && (
          <>
            <a href={`/report/${reportId}/html`} target="_blank" rel="noreferrer" className="link-btn">
              HTML Report
            </a>
            <a href={`/report/${reportId}`} target="_blank" rel="noreferrer" className="link-btn">
              JSON
            </a>
          </>
        )}
      </div>
    </header>
  );
}
