export type WorkspaceSection =
  | 'issues'
  | 'journeys'
  | 'accessibility'
  | 'console'
  | 'security'
  | 'content'
  | 'diagnostics'
  | 'raw';

interface SideNavProps {
  active: WorkspaceSection;
  onSelect: (section: WorkspaceSection) => void;
  scanActive?: boolean;
  issueCount?: number;
  showIssueCount?: boolean;
}

const ITEMS: {
  id: WorkspaceSection;
  label: string;
  icon: string;
}[] = [
  { id: 'issues', label: 'Exploration', icon: 'search' },
  { id: 'accessibility', label: 'Accessibility', icon: 'visibility' },
  { id: 'security', label: 'Security', icon: 'security' },
  { id: 'diagnostics', label: 'Performance', icon: 'speed' },
  { id: 'content', label: 'Compliance', icon: 'fact_check' },
];

const EXTRA: { id: WorkspaceSection; label: string; icon: string }[] = [
  { id: 'journeys', label: 'Journeys', icon: 'route' },
  { id: 'console', label: 'Console', icon: 'terminal' },
  { id: 'raw', label: 'Raw Observations', icon: 'data_object' },
];

export function SideNav({ active, onSelect, scanActive, issueCount = 0, showIssueCount = true }: SideNavProps) {
  const primaryActive = ITEMS.some((i) => i.id === active) ? active : 'issues';

  return (
    <aside className="fixed left-0 top-16 h-[calc(100vh-64px)] w-72 bg-surface-container-lowest border-r border-white/5 flex flex-col gap-4 p-4 z-40">
      <div className="mb-2 px-2">
        <div className="flex items-center gap-3 mb-1">
          <div className="w-10 h-10 rounded-lg bg-primary/20 flex items-center justify-center text-primary border border-primary/20">
            <span className="material-symbols-outlined text-2xl">token</span>
          </div>
          <div>
            <h2 className="text-lg font-bold text-primary leading-tight">Project Alpha</h2>
            <p className="label-caps text-secondary-fixed-dim text-[10px]">Autonomous Scan v2.4</p>
          </div>
        </div>
        {showIssueCount && issueCount > 0 && (
          <p className="mt-2 label-caps text-[10px] text-error bg-error-container/20 px-2 py-1 rounded border border-error/20 inline-block">
            {issueCount} ISSUES DETECTED
          </p>
        )}
      </div>

      <nav className="flex flex-col gap-1">
        {ITEMS.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => onSelect(item.id)}
            className={
              primaryActive === item.id
                ? 'bg-primary-container text-on-primary-container rounded-lg shadow-[0_0_12px_rgba(255,179,175,0.3)] translate-x-1 flex items-center gap-3 p-3 transition-all text-left'
                : 'text-secondary-fixed-dim hover:bg-surface-variant flex items-center gap-3 p-3 rounded-lg transition-all text-left'
            }
          >
            <span className="material-symbols-outlined">{item.icon}</span>
            <span className="label-caps">{item.label}</span>
          </button>
        ))}
      </nav>

      <div className="flex flex-col gap-1 border-t border-white/5 pt-3">
        {EXTRA.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => onSelect(item.id)}
            className={
              active === item.id
                ? 'bg-primary/15 text-primary flex items-center gap-3 p-3 rounded-lg transition-all text-left'
                : 'text-secondary-fixed-dim hover:bg-surface-variant flex items-center gap-3 p-3 rounded-lg transition-all text-left'
            }
          >
            <span className="material-symbols-outlined text-lg">{item.icon}</span>
            <span className="label-caps text-[10px]">{item.label}</span>
          </button>
        ))}
      </div>

      <div className="mt-4 px-2">
        <button
          type="button"
          className={`w-full py-2 rounded label-caps flex items-center justify-center gap-2 ${
            scanActive
              ? 'bg-error-container text-on-error-container animate-pulse-red'
              : 'bg-surface-container text-on-surface-variant border border-white/10'
          }`}
        >
          {scanActive && <span className="w-2 h-2 bg-white rounded-full animate-pulse" />}
          {scanActive ? 'Live Status' : 'Idle'}
        </button>
      </div>

      <div className="mt-auto flex flex-col gap-1 border-t border-white/5 pt-4">
        <a
          href="/docs"
          className="text-secondary-fixed-dim hover:bg-surface-variant flex items-center gap-3 p-3 rounded-lg transition-all"
        >
          <span className="material-symbols-outlined">help</span>
          <span className="label-caps">Support</span>
        </a>
        <a
          href="/docs"
          className="text-secondary-fixed-dim hover:bg-surface-variant flex items-center gap-3 p-3 rounded-lg transition-all"
        >
          <span className="material-symbols-outlined">code</span>
          <span className="label-caps">API Docs</span>
        </a>
      </div>
    </aside>
  );
}
