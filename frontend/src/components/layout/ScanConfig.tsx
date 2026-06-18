import { ScanStatusBadge, resolveScanPhase } from './ScanStatusBadge';

interface ScanConfigProps {
  mode: 'url' | 'github';
  target: string;
  customInstructions: string;
  viewportMode: 'desktop' | 'mobile';
  headed: boolean;
  running: boolean;
  status: string;
  reportId: string | null;
  elapsed?: string;
  stats: { raw: number; objective: number; suppressed: number };
  onModeChange: (m: 'url' | 'github') => void;
  onTargetChange: (t: string) => void;
  onCustomInstructionsChange: (t: string) => void;
  onViewportModeChange: (m: 'desktop' | 'mobile') => void;
  onHeadedChange: (v: boolean) => void;
  onRun: () => void;
}

export function ScanConfig({
  mode,
  target,
  customInstructions,
  viewportMode,
  headed,
  running,
  status,
  reportId,
  elapsed,
  stats,
  onModeChange,
  onTargetChange,
  onCustomInstructionsChange,
  onViewportModeChange,
  onHeadedChange,
  onRun,
}: ScanConfigProps) {
  const phase = resolveScanPhase(running, status);
  const isScanning = phase === 'scanning';
  const showStats = !isScanning && (stats.objective > 0 || stats.raw > 0);

  return (
    <div className="p-4 border-b border-white/5 bg-surface-container-lowest space-y-3 shrink-0">
      <ScanStatusBadge phase={phase} elapsed={elapsed} />

      <div className="flex gap-1 p-1 bg-surface-container rounded border border-white/5">
        <button
          type="button"
          onClick={() => onModeChange('url')}
          disabled={isScanning}
          className={`flex-1 py-1.5 rounded text-xs font-semibold label-caps ${
            mode === 'url' ? 'bg-primary-container text-on-primary-container' : 'text-on-surface-variant'
          }`}
        >
          URL
        </button>
        <button
          type="button"
          onClick={() => onModeChange('github')}
          disabled={isScanning}
          className={`flex-1 py-1.5 rounded text-xs font-semibold label-caps ${
            mode === 'github' ? 'bg-primary-container text-on-primary-container' : 'text-on-surface-variant'
          }`}
        >
          GitHub
        </button>
      </div>
      <input
        className="w-full bg-black border border-white/10 rounded px-3 py-2 text-sm text-on-surface outline-none focus:border-primary/50 disabled:opacity-60"
        value={target}
        onChange={(e) => onTargetChange(e.target.value)}
        disabled={isScanning}
        placeholder={mode === 'url' ? 'https://example.com' : 'https://github.com/org/repo'}
      />
      {mode === 'url' && (
        <>
          <div className="flex gap-2">
            <select
              className="flex-1 bg-black border border-white/10 rounded px-3 py-2 text-sm text-on-surface outline-none focus:border-primary/50 disabled:opacity-60"
              value={viewportMode}
              onChange={(e) => onViewportModeChange(e.target.value as 'desktop' | 'mobile')}
              disabled={isScanning}
            >
              <option value="desktop">Desktop viewport</option>
              <option value="mobile">Mobile viewport</option>
            </select>
            <label className="flex items-center gap-2 text-xs text-on-surface-variant px-2 border border-white/10 rounded">
              <input
                type="checkbox"
                checked={headed}
                onChange={(e) => onHeadedChange(e.target.checked)}
                disabled={isScanning}
              />
              Watch browser
            </label>
          </div>
          <textarea
            className="w-full min-h-[120px] bg-black border border-white/10 rounded px-3 py-2 text-xs font-mono text-on-surface outline-none focus:border-primary/50 disabled:opacity-60"
            value={customInstructions}
            onChange={(e) => onCustomInstructionsChange(e.target.value)}
            disabled={isScanning}
            placeholder={`goto https://example.com
swipe selector=.carousel direction=left ms=300
click text=Learn More expect_navigation=true
checkpoint`}
          />
        </>
      )}
      <button
        type="button"
        onClick={onRun}
        disabled={isScanning || !target.trim()}
        className="w-full py-2.5 bg-primary-container text-on-primary-container rounded-lg label-caps font-bold hover:brightness-110 disabled:opacity-50 transition-all"
      >
        {isScanning ? 'Scanning…' : 'Run QA Scan'}
      </button>

      {showStats && (
        <div className="flex flex-wrap gap-2 text-[10px] label-caps">
          <span className="px-2 py-0.5 rounded bg-primary/10 text-primary">
            {stats.objective} Objective Issue{stats.objective === 1 ? '' : 's'}
          </span>
          {stats.raw > 0 && (
            <span className="px-2 py-0.5 rounded bg-surface-container text-on-surface-variant">
              {stats.raw} Raw
            </span>
          )}
        </div>
      )}

      {reportId && !isScanning && (
        <p className="text-[10px] text-on-surface-variant font-mono truncate">Report {reportId}</p>
      )}
    </div>
  );
}
