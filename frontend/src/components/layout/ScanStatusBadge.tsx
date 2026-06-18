type ScanPhase = 'idle' | 'scanning' | 'done' | 'failed';

interface ScanStatusBadgeProps {
  phase: ScanPhase;
  elapsed?: string;
  currentPhase?: string;
}

export function ScanStatusBadge({ phase, elapsed, currentPhase }: ScanStatusBadgeProps) {
  const styles: Record<ScanPhase, string> = {
    idle: 'bg-surface-container text-on-surface-variant border-white/10',
    scanning: 'bg-error-container/30 text-error border-error/40 animate-pulse',
    done: 'bg-primary/15 text-primary border-primary/30',
    failed: 'bg-error-container text-on-error-container border-error/50',
  };
  const labels: Record<ScanPhase, string> = {
    idle: 'IDLE',
    scanning: 'SCANNING',
    done: 'DONE',
    failed: 'FAILED',
  };

  return (
    <div className="flex items-center gap-3">
      <span
        className={`label-caps text-[11px] px-3 py-1.5 rounded-lg border font-bold flex items-center gap-2 ${styles[phase]}`}
      >
        {phase === 'scanning' && (
          <span className="w-2 h-2 rounded-full bg-error animate-pulse shadow-[0_0_8px_#ffb3af]" />
        )}
        {phase === 'done' && <span className="material-symbols-outlined text-sm">check_circle</span>}
        {phase === 'failed' && <span className="material-symbols-outlined text-sm">error</span>}
        {labels[phase]}
      </span>
      {elapsed && (
        <span className="font-mono text-sm text-on-surface-variant tabular-nums">{elapsed}</span>
      )}
      {currentPhase && phase === 'scanning' && (
        <span className="label-caps text-[10px] text-on-surface-variant truncate max-w-[180px]">
          {currentPhase}
        </span>
      )}
    </div>
  );
}

export function resolveScanPhase(
  running: boolean,
  status: string,
): ScanPhase {
  if (status === 'failed') return 'failed';
  if (status === 'completed' || status === 'complete') return 'done';
  if (running || status === 'running' || status === 'started') return 'scanning';
  return 'idle';
}
