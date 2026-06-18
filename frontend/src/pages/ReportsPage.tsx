import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import type { Finding, ScanState } from '../types';
import { fetchScan } from '../hooks/useScanWebSocket';
import { AppHeader } from '../components/layout/AppHeader';
import { SideNav } from '../components/layout/SideNav';
import { ReleaseReadinessCards } from '../components/ReleaseReadinessCards';
import { screenshotUrl } from '../utils/screenshots';

export function ReportsPage() {
  const [params] = useSearchParams();
  const scanId = params.get('id');
  const [state, setState] = useState<ScanState | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!scanId) return;
    setLoading(true);
    setError(null);
    fetchScan(scanId)
      .then(setState)
      .catch((e) => setError(String(e)))
      .finally(() => setLoading(false));
  }, [scanId]);

  const findings = useMemo(() => {
    const list = state?.findings ?? [];
    return [...list].sort((a, b) => severityWeight(b.severity) - severityWeight(a.severity));
  }, [state?.findings]);

  const executiveSummary = state?.qc_sections?.executive_summary as Record<string, unknown> | undefined;
  const productionCount = (executiveSummary?.production_defects as number | undefined) ?? findings.length;
  const topFinding = findings[0];

  return (
    <div className="min-h-screen bg-background">
      <AppHeader active="reports" />

      <SideNav active="accessibility" onSelect={() => {}} scanActive={false} issueCount={productionCount} />

      <main className="lg:ml-72 mt-16 p-gutter md:p-margin-desktop min-h-[calc(100vh-64px)]">
        <div className="mb-8 flex flex-col md:flex-row md:items-end justify-between gap-4">
          <div>
            <span className="label-caps text-primary mb-2 block">System Diagnostics</span>
            <h1 className="text-2xl md:text-3xl font-bold text-on-surface">
              Scan Report:{' '}
              {state?.target ? hostname(state.target) : 'Crestline Global'}{' '}
              <span className="text-on-surface-variant/60 font-normal">(Production)</span>
            </h1>
          </div>
          <div className="flex gap-2">
            {scanId && (
              <>
                <a
                  href={`/report/${scanId}/html`}
                  target="_blank"
                  rel="noreferrer"
                  className="px-4 py-2 glass-card rounded label-caps hover:border-primary transition-colors"
                >
                  Download PDF
                </a>
                <Link
                  to="/workspace"
                  className="px-4 py-2 bg-error text-on-error label-caps rounded electric-glow hover:brightness-110"
                >
                  Rerun Scan
                </Link>
              </>
            )}
          </div>
        </div>

        {!scanId && (
          <div className="glass-card p-12 rounded-xl text-center">
            <p className="text-on-surface-variant mb-4">No report selected. Run a scan from the workspace first.</p>
            <Link to="/workspace" className="text-primary label-caps hover:underline">
              Go to Workspace →
            </Link>
          </div>
        )}

        {loading && <p className="text-on-surface-variant">Loading report…</p>}
        {error && <p className="text-error">{error}</p>}

        {scanId && state && (
          <>
            <ReleaseReadinessCards summary={executiveSummary} />

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
              <MetricCard
                label="Release Score"
                value={String(executiveSummary?.release_readiness_score ?? '—')}
                suffix="/100"
                icon="verified"
                progress={(executiveSummary?.release_readiness_score as number | undefined) ?? 0}
              />
              <MetricCard
                label="Critical Defects"
                value={String(executiveSummary?.critical_defects ?? findings.filter((f) => f.severity === 'CRITICAL').length)}
                suffix="Blockers"
                icon="security"
                danger={((executiveSummary?.critical_defects as number | undefined) ?? 0) > 0}
                subtext={executiveSummary?.ship_verdict as string | undefined}
              />
              <MetricCard
                label="Fix Effort"
                value={String(executiveSummary?.estimated_fix_effort ?? 'unknown')}
                suffix=""
                icon="speed"
              />
            </div>

            <div className="grid grid-cols-1 xl:grid-cols-1 gap-8">
              <div className="space-y-4">
                <div className="flex items-center justify-between mb-4">
                  <h3 className="label-caps text-on-surface border-l-2 border-primary pl-3">
                    Production Defects ({productionCount})
                  </h3>
                </div>
                {findings.length === 0 && (
                  <p className="text-on-surface-variant">No production defects in this report.</p>
                )}
                {findings.slice(0, 12).map((f) => (
                  <FindingRow key={f.id} finding={f} />
                ))}
                <div className="relative w-full h-48 rounded overflow-hidden mt-8 glass-card">
                  <div className="absolute inset-0 bg-gradient-to-br from-primary/10 via-surface-container to-surface" />
                  <div className="absolute bottom-4 left-4">
                    <p className="label-caps text-primary">Live Scan Stream</p>
                    <p className="text-xs text-on-surface-variant">Evidence captured during autonomous exploration</p>
                  </div>
                </div>
              </div>

              <div className="space-y-6">
                <div className="glass-card p-6 rounded border-primary/20 bg-gradient-to-br from-surface-container-high to-surface">
                  <div className="flex items-center gap-2 mb-6">
                    <span className="material-symbols-outlined text-primary">psychology</span>
                    <h3 className="label-caps text-primary">AI Remediation</h3>
                  </div>
                  <div className="space-y-4">
                    <div className="p-3 bg-primary/5 rounded border-l-2 border-primary">
                      <p className="text-sm text-on-surface leading-relaxed">
                        {topFinding
                          ? `Detected: ${topFinding.title}. ${topFinding.description?.slice(0, 200) || ''}`
                          : 'Run a scan to receive AI-assisted remediation suggestions for verified findings.'}
                      </p>
                    </div>
                    {topFinding?.suggested_fix && (
                      <>
                        <p className="label-caps text-[10px] text-on-surface-variant">PROPOSED FIX</p>
                        <div className="bg-[#050505] p-4 rounded font-mono text-sm text-error whitespace-pre-wrap">
                          {topFinding.suggested_fix}
                        </div>
                      </>
                    )}
                    <div className="flex flex-col gap-3 pt-2">
                      <button type="button" className="w-full py-3 bg-primary text-on-primary label-caps rounded font-bold hover:brightness-110">
                        Apply Automated Patch
                      </button>
                      <button type="button" className="w-full py-3 border border-white/10 label-caps rounded hover:bg-white/5">
                        Request Manual Review
                      </button>
                    </div>
                  </div>
                </div>

                <div className="glass-card p-6 rounded bg-surface-container-lowest">
                  <h4 className="label-caps text-on-surface mb-4">Historical Trends</h4>
                  <div className="flex items-end gap-2 h-24">
                    {[20, 45, 35, 75, 90, 10].map((h, i) => (
                      <div
                        key={i}
                        className={`w-full rounded-t ${i === 4 ? 'bg-primary' : i === 5 ? 'bg-error' : 'bg-surface-variant'}`}
                        style={{ height: `${h}%` }}
                      />
                    ))}
                  </div>
                  <p className="mt-4 text-xs text-on-surface-variant">
                    Security incidents have increased by <span className="text-error font-bold">12%</span> since last
                    deployment.
                  </p>
                </div>
              </div>
            </div>
          </>
        )}
      </main>

      <footer className="lg:ml-72 w-full py-8 px-gutter flex flex-col md:flex-row justify-between items-center gap-4 border-t border-white/5 bg-surface-container-lowest">
        <span className="label-caps text-on-surface">© 2024 QA Agent Autonomous Systems. All rights reserved.</span>
        <div className="flex gap-6">
          {['Privacy Policy', 'Terms of Service', 'Security Disclosure', 'System Status'].map((l) => (
            <a key={l} href="#" className="label-caps text-on-tertiary-fixed-variant hover:text-primary">
              {l}
            </a>
          ))}
        </div>
      </footer>
    </div>
  );
}

function MetricCard({
  label,
  value,
  suffix,
  icon,
  progress,
  danger,
  subtext,
  sparkline,
}: {
  label: string;
  value: string;
  suffix: string;
  icon: string;
  progress?: number;
  danger?: boolean;
  subtext?: string;
  sparkline?: boolean;
}) {
  return (
    <div className={`glass-card p-6 rounded relative overflow-hidden ${danger ? 'border-error/30' : ''}`}>
      <div className="flex justify-between items-start mb-4">
        <span className={`label-caps ${danger ? 'text-error' : 'text-on-surface-variant'}`}>{label}</span>
        <span className={`material-symbols-outlined ${danger ? 'text-error' : 'text-primary'}`}>{icon}</span>
      </div>
      <div className="flex items-baseline gap-2">
        <span className={`text-4xl font-black ${danger ? 'text-error' : 'text-on-surface'}`}>{value}</span>
        <span className={`label-caps ${danger ? 'text-error/80' : 'text-on-surface-variant'}`}>{suffix}</span>
      </div>
      {progress != null && (
        <div className="mt-4 w-full bg-surface-container-highest h-1.5 rounded-full overflow-hidden">
          <div className="bg-primary h-full transition-all" style={{ width: `${progress}%` }} />
        </div>
      )}
      {subtext && <p className="mt-4 text-sm text-on-surface-variant">{subtext}</p>}
      {sparkline && (
        <div className="mt-4 flex gap-1 items-end h-8">
          {[100, 60, 40, 70, 50].map((h, i) => (
            <div key={i} className="w-1 bg-primary rounded-t" style={{ height: `${h * 0.3}%`, minHeight: 4 }} />
          ))}
        </div>
      )}
    </div>
  );
}

function FindingRow({ finding }: { finding: Finding }) {
  const thumb = screenshotUrl(finding.annotated_screenshot_path || finding.screenshot);
  return (
    <div className="glass-card p-5 rounded flex flex-col md:flex-row items-start md:items-center justify-between gap-4 hover:bg-surface-container-high transition-all">
      <div className="flex gap-4 items-start">
        {thumb && <img src={thumb} alt="" className="w-16 h-10 object-cover rounded border border-white/10" />}
        <div className="mt-1 w-2 h-2 rounded-full bg-error shrink-0 hidden md:block" />
        <div>
          <h4 className="font-bold text-on-surface">{finding.title}</h4>
          <p className="font-mono text-sm text-on-surface-variant mt-1">
            Found in <span className="text-primary">{shortPath(finding.page_url)}</span>
          </p>
        </div>
      </div>
      <div className="flex items-center gap-4 w-full md:w-auto justify-between md:justify-end">
        <span className="px-3 py-1 bg-error-container text-on-error-container label-caps text-[10px] rounded border border-error/20">
          {finding.severity}
        </span>
        <span className="flex items-center gap-2 label-caps text-primary">
          View Evidence
          <span className="material-symbols-outlined text-sm">arrow_forward</span>
        </span>
      </div>
    </div>
  );
}

function severityWeight(s: string): number {
  return { CRITICAL: 4, HIGH: 3, MEDIUM: 2, LOW: 1 }[s] ?? 0;
}

function estimateA11yScore(findings: Finding[]): number {
  const a11y = findings.filter((f) => f.type === 'accessibility').length;
  return Math.max(40, 100 - a11y * 4);
}

function hostname(url?: string): string {
  if (!url) return 'Unknown';
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}

function shortPath(url?: string): string {
  if (!url) return '/';
  try {
    const u = new URL(url);
    return u.pathname + u.search;
  } catch {
    return url;
  }
}
