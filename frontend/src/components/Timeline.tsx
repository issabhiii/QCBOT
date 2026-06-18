import type { ScanEvent } from '../types';

interface Props {
  events: ScanEvent[];
  scanning?: boolean;
  showEventCount?: boolean;
}

const EVENT_STYLES: Record<string, { label: string; color: 'primary' | 'error' | 'muted' }> = {
  scan_started: { label: 'SCAN STARTED', color: 'primary' },
  scan_completed: { label: 'SCAN COMPLETE', color: 'primary' },
  scan_failed: { label: 'SCAN FAILED', color: 'error' },
  phase_started: { label: 'PHASE START', color: 'muted' },
  phase_completed: { label: 'PHASE DONE', color: 'primary' },
  phase_timeout: { label: 'TIMEOUT', color: 'error' },
  task_timeout: { label: 'TASK TIMEOUT', color: 'error' },
  page_scanning: { label: 'PAGE OPEN', color: 'muted' },
  page_discovered: { label: 'PAGE FOUND', color: 'muted' },
  screenshot_taken: { label: 'SCREENSHOT', color: 'primary' },
  screenshot_saved: { label: 'EVIDENCE SAVED', color: 'primary' },
  evidence_generated: { label: 'EVIDENCE', color: 'primary' },
  evidence_progress: { label: 'EVIDENCE', color: 'primary' },
  reporting_normalize: { label: 'NORMALIZING', color: 'muted' },
  reporting_evidence: { label: 'EVIDENCE PACK', color: 'primary' },
  reporting_ai_review: { label: 'AI REVIEW', color: 'primary' },
  ai_review_started: { label: 'AI REVIEW', color: 'primary' },
  ai_finding_review_started: { label: 'AI CHECK', color: 'muted' },
  ai_finding_review_completed: { label: 'AI CHECK', color: 'primary' },
  ai_finding_review_failed: { label: 'AI TIMEOUT', color: 'error' },
  issue_found: { label: 'ISSUE FOUND', color: 'error' },
  report_generated: { label: 'REPORT', color: 'primary' },
  click_action: { label: 'CLICK EVENT', color: 'primary' },
};

function dotColor(color: string) {
  if (color === 'error') return 'bg-error ring-error/10';
  if (color === 'primary') return 'bg-primary ring-primary/10';
  return 'bg-secondary-container ring-white/5';
}

function labelColor(color: string) {
  if (color === 'error') return 'text-error';
  if (color === 'primary') return 'text-primary';
  return 'text-on-surface-variant';
}

export function Timeline({ events, scanning = false, showEventCount = false }: Props) {
  const recent = events.slice(-80).reverse();

  return (
    <>
      <div className="p-4 border-b border-white/5 flex items-center justify-between shrink-0">
        <h3 className="label-caps text-on-surface">REAL-TIME EVENTS</h3>
        <div className="flex gap-1">
          <div className={`w-2 h-2 rounded-full bg-secondary-fixed-dim ${scanning ? 'animate-pulse' : ''}`} />
          <div className={`w-2 h-2 rounded-full bg-error ${scanning ? 'animate-pulse' : ''}`} />
          <div className={`w-2 h-2 rounded-full bg-primary ${scanning ? 'animate-pulse' : ''}`} />
        </div>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden custom-scrollbar p-4 space-y-4">
        {recent.length === 0 && (
          <p className="text-sm text-on-surface-variant">Activity feed will appear when a scan starts.</p>
        )}
        {recent.map((e, i) => {
          const style = EVENT_STYLES[e.event_type] || {
            label: e.event_type.toUpperCase().replace(/_/g, ' '),
            color: 'muted' as const,
          };
          const isError = style.color === 'error';
          return (
            <div key={`${e.timestamp}-${i}`} className="relative pl-6 pb-4 border-l border-white/10">
              <div
                className={`absolute -left-[5px] top-0 w-2.5 h-2.5 rounded-full ring-4 ${dotColor(style.color)}`}
              />
              <div className="flex justify-between items-start mb-1 gap-2">
                <span className={`label-caps text-[10px] ${labelColor(style.color)}`}>{style.label}</span>
                <span className="font-mono text-[10px] text-on-surface-variant shrink-0">
                  {formatTime(e.timestamp)}
                </span>
              </div>
              <div
                className={`p-2 rounded border font-mono text-[12px] break-words ${
                  isError
                    ? 'bg-error-container/10 border-error/20 text-error'
                    : 'bg-surface border-white/5 text-on-surface-variant'
                }`}
              >
                {e.message}
              </div>
            </div>
          );
        })}
      </div>

      <div className="p-4 bg-black/40 border-t border-white/5 space-y-3 shrink-0">
        {scanning ? (
          <div className="flex items-center gap-3 p-3 bg-surface-container rounded-lg border border-primary/20">
            <div className="w-8 h-8 rounded-full bg-primary/10 flex items-center justify-center shrink-0">
              <span className="material-symbols-outlined text-primary text-sm animate-spin">sync</span>
            </div>
            <div className="min-w-0">
              <p className="label-caps text-[10px] text-on-surface">SCAN IN PROGRESS</p>
              <div className="w-full h-1 bg-surface rounded-full mt-1 overflow-hidden">
                <div className="w-2/3 h-full bg-primary animate-pulse" />
              </div>
            </div>
          </div>
        ) : (
          <p className="text-[11px] text-on-surface-variant label-caps">
            {events.length > 0 ? 'Scan log ready' : 'Waiting for scan'}
          </p>
        )}
        {showEventCount && (
          <div className="flex justify-between text-[11px] label-caps">
            <span className="text-on-surface-variant">TOTAL EVENTS</span>
            <span className="text-on-surface">{events.length}</span>
          </div>
        )}
      </div>
    </>
  );
}

function formatTime(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch {
    return '--:--:--';
  }
}
