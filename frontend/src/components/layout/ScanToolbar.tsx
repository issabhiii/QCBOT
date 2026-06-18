interface ScanToolbarProps {
  url: string;
  scanning: boolean;
  editable?: boolean;
  elapsed?: string;
  statusPhase?: 'idle' | 'scanning' | 'done' | 'failed';
  currentPhase?: string;
  onUrlChange?: (url: string) => void;
  onSubmitUrl?: () => void;
  onRefresh?: () => void;
}

export function ScanToolbar({
  url,
  scanning,
  editable = false,
  elapsed,
  statusPhase = 'idle',
  currentPhase,
  onUrlChange,
  onSubmitUrl,
  onRefresh,
}: ScanToolbarProps) {
  return (
    <section className="h-14 border-b border-white/5 flex items-center justify-between px-6 bg-surface-container-low shrink-0 gap-4">
      <div className="flex items-center gap-4 flex-1 min-w-0">
        <span className="material-symbols-outlined text-lg text-on-surface-variant shrink-0">lock</span>
        <div className="flex-1 bg-black border border-white/10 rounded px-3 py-1 flex items-center gap-3 min-w-0">
          <span className="text-primary label-caps text-[10px] shrink-0">GET</span>
          <input
            className="bg-transparent border-none focus:ring-0 text-on-surface font-mono text-sm w-full outline-none min-w-0"
            readOnly={!editable || scanning}
            type="text"
            value={url}
            placeholder="https://example.com"
            onChange={(e) => onUrlChange?.(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && editable && !scanning) onSubmitUrl?.();
            }}
          />
        </div>
      </div>
      <div className="flex items-center gap-4 shrink-0">
        {statusPhase === 'scanning' && (
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-error animate-pulse shadow-[0_0_8px_#ffb3af]" />
            <span className="label-caps text-error hidden sm:inline">SCANNING</span>
            {elapsed && <span className="font-mono text-sm text-on-surface tabular-nums">{elapsed}</span>}
            {currentPhase && (
              <span className="label-caps text-[10px] text-on-surface-variant hidden lg:inline truncate max-w-[140px]">
                {currentPhase}
              </span>
            )}
          </div>
        )}
        {statusPhase === 'done' && (
          <span className="label-caps text-primary px-2 py-1 rounded border border-primary/30 bg-primary/10">
            DONE {elapsed && `· ${elapsed}`}
          </span>
        )}
        {statusPhase === 'failed' && (
          <span className="label-caps text-error px-2 py-1 rounded border border-error/30 bg-error-container/20">
            FAILED
          </span>
        )}
        <div className="h-6 w-px bg-white/10 hidden sm:block" />
        <div className="hidden sm:flex bg-surface-container rounded p-1 border border-white/5">
          <button type="button" className="p-1 px-2 bg-surface-variant rounded text-on-surface">
            <span className="material-symbols-outlined text-lg">desktop_windows</span>
          </button>
          <button type="button" className="p-1 px-2 text-on-surface-variant hover:text-on-surface">
            <span className="material-symbols-outlined text-lg">smartphone</span>
          </button>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          className="text-on-surface-variant hover:text-primary transition-colors"
          title="Refresh scan state"
        >
          <span className="material-symbols-outlined">refresh</span>
        </button>
      </div>
    </section>
  );
}
