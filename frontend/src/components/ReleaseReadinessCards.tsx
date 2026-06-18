interface ExecutiveSummary {
  release_readiness_score?: number;
  can_ship?: boolean;
  ship_verdict?: string;
  production_defects?: number;
  business_risks?: number;
  accessibility_findings?: number;
  compliance_notes?: number;
  critical_defects?: number;
  high_priority_defects?: number;
  medium_defects?: number;
  estimated_fix_effort?: string;
}

interface Props {
  summary?: ExecutiveSummary | null;
  scanning?: boolean;
}

export function ReleaseReadinessCards({ summary, scanning }: Props) {
  if (!summary && !scanning) return null;

  const score = summary?.release_readiness_score ?? 0;
  const canShip = summary?.can_ship ?? false;

  return (
    <section className="px-4 py-3 border-b border-white/5 bg-surface-container-lowest shrink-0 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="label-caps text-on-surface-variant">Release Readiness</span>
        {!scanning && summary && (
          <span
            className={`label-caps px-2 py-1 rounded text-xs ${
              canShip ? 'bg-primary/15 text-primary border border-primary/30' : 'bg-error-container/20 text-error border border-error/30'
            }`}
          >
            {summary.ship_verdict || (canShip ? 'Ready to ship' : 'Not ready')}
          </span>
        )}
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-2">
        <Metric label="Score" value={scanning ? '…' : String(score)} highlight />
        <Metric label="Critical" value={scanning ? '…' : String(summary?.critical_defects ?? 0)} tone="error" />
        <Metric label="High" value={scanning ? '…' : String(summary?.high_priority_defects ?? 0)} tone="warn" />
        <Metric label="Medium" value={scanning ? '…' : String(summary?.medium_defects ?? 0)} />
        <Metric label="Production" value={scanning ? '…' : String(summary?.production_defects ?? 0)} highlight />
        <Metric label="Business" value={scanning ? '…' : String(summary?.business_risks ?? 0)} muted />
        <Metric label="Accessibility" value={scanning ? '…' : String(summary?.accessibility_findings ?? 0)} muted />
        <Metric label="Compliance" value={scanning ? '…' : String(summary?.compliance_notes ?? 0)} muted />
      </div>

      {summary?.estimated_fix_effort && !scanning && (
        <p className="text-xs text-on-surface-variant">
          Estimated fix effort: <span className="text-on-surface capitalize">{summary.estimated_fix_effort}</span>
        </p>
      )}
    </section>
  );
}

function Metric({
  label,
  value,
  highlight,
  muted,
  tone,
}: {
  label: string;
  value: string;
  highlight?: boolean;
  muted?: boolean;
  tone?: 'error' | 'warn';
}) {
  const valueClass = tone === 'error' ? 'text-error' : tone === 'warn' ? 'text-[#f9a825]' : highlight ? 'text-primary' : muted ? 'text-on-surface-variant' : 'text-on-surface';
  return (
    <div className="rounded-lg border border-white/5 bg-black/30 px-3 py-2 min-w-0">
      <div className={`text-lg font-bold tabular-nums ${valueClass}`}>{value}</div>
      <div className="text-[10px] label-caps text-on-surface-variant truncate">{label}</div>
    </div>
  );
}
