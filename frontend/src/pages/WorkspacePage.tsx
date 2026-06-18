import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { AIReviewSummary, DeploymentDiscoverySummary, Finding, ScanEvent, ScanProgress } from '../types';
import { useScanPoller, useScanWebSocket, startScan } from '../hooks/useScanWebSocket';
import { formatElapsed, useScanTimer } from '../hooks/useScanTimer';
import { FindingsPanel } from '../components/FindingsPanel';
import { ReleaseReadinessCards } from '../components/ReleaseReadinessCards';
import { EvidenceViewer } from '../components/EvidenceViewer';
import { Timeline } from '../components/Timeline';
import { FixDetailsPanel } from '../components/FixDetailsPanel';
import { ProgressCards } from '../components/ProgressCards';
import { ConsolePanel } from '../components/ConsolePanel';
import { QCSectionsPanel } from '../components/QCSectionsPanel';
import { AppHeader } from '../components/layout/AppHeader';
import { SideNav, type WorkspaceSection } from '../components/layout/SideNav';
import { ScanToolbar } from '../components/layout/ScanToolbar';
import { ScanConfig } from '../components/layout/ScanConfig';
import { resolveScanPhase } from '../components/layout/ScanStatusBadge';

const EMPTY_PROGRESS: ScanProgress = {
  repository_analysis: 'pending',
  exploration: 'pending',
  accessibility: 'pending',
  layout: 'pending',
  responsive: 'pending',
  network: 'pending',
  interaction_testing: 'pending',
  security: 'pending',
  performance: 'pending',
  reporting: 'pending',
};

function mergeFinding(list: Finding[], incoming: Finding): Finding[] {
  const map = new Map(list.map((f) => [f.id, f]));
  map.set(incoming.id, incoming);
  return Array.from(map.values());
}

export function WorkspacePage() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<'url' | 'github'>('url');
  const [target, setTarget] = useState('http://127.0.0.1:5173/');
  const [customInstructions, setCustomInstructions] = useState('');
  const [viewportMode, setViewportMode] = useState<'desktop' | 'mobile'>('desktop');
  const [headed, setHeaded] = useState(true);
  const [scanId, setScanId] = useState<string | null>(null);
  const [events, setEvents] = useState<ScanEvent[]>([]);
  const [liveFindings, setLiveFindings] = useState<Finding[]>([]);
  const [selectedFinding, setSelectedFinding] = useState<Finding | null>(null);
  const [running, setRunning] = useState(false);
  const [scanStartedAt, setScanStartedAt] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<WorkspaceSection>('issues');
  const [currentPhase, setCurrentPhase] = useState<string>('');

  const { state, setState, refresh } = useScanPoller(scanId);

  const status = state?.status ?? (running ? 'running' : 'idle');
  const scanPhase = resolveScanPhase(running, status);
  const isScanning = scanPhase === 'scanning';
  const elapsedSec = useScanTimer(scanStartedAt, isScanning);
  const elapsedLabel = scanStartedAt ? formatElapsed(elapsedSec) : undefined;

  useEffect(() => {
    if (!state) return;
    if (state.status === 'completed' || state.status === 'failed' || state.status === 'complete') {
      setRunning(false);
      setCurrentPhase('');
    }
  }, [state?.status]);

  const handleEvent = useMemo(
    () => (event: ScanEvent) => {
      setEvents((prev) => [...prev, event]);

      if (event.event_type === 'phase_started' && event.payload?.phase) {
        setCurrentPhase(String(event.payload.phase).replace(/_/g, ' '));
      }
      if (event.event_type === 'reporting_normalize') {
        setCurrentPhase('normalizing findings');
      }
      if (event.event_type === 'reporting_evidence' || event.event_type === 'evidence_progress') {
        const idx = event.payload?.index as number | undefined;
        const total = event.payload?.total as number | undefined;
        if (idx && total) {
          setCurrentPhase(`evidence ${idx}/${total}`);
        } else {
          setCurrentPhase('attaching evidence');
        }
      }
      if (event.event_type === 'reporting_ai_review' || event.event_type === 'ai_review_started') {
        const total = (event.payload?.count ?? event.payload?.total) as number | undefined;
        setCurrentPhase(total ? `AI review (0/${total})` : 'AI review');
      }
      if (event.event_type === 'ai_finding_review_started' || event.event_type === 'ai_finding_review_completed') {
        const idx = event.payload?.index as number | undefined;
        const total = event.payload?.total as number | undefined;
        if (idx && total) {
          setCurrentPhase(`AI review (${idx}/${total})`);
        }
      }
      if (event.event_type === 'phase_completed' || event.event_type === 'phase_timeout') {
        setCurrentPhase('');
      }

      if (event.event_type === 'page_scanning' || event.event_type === 'page_discovered') {
        const pageUrl = (event.payload?.url as string) || undefined;
        if (pageUrl) {
          setState((s) => (s ? { ...s, current_page: pageUrl, current_action: event.message } : s));
        }
      }

      if (event.event_type === 'journey_step' || event.event_type === 'journey_step_completed') {
        const action = event.payload?.action as string | undefined;
        const step = event.payload?.step_number as number | undefined;
        if (step && action) {
          setCurrentPhase(`journey step ${step}: ${action}`);
        }
      }

      if (event.event_type === 'journey_started') {
        setCurrentPhase(event.payload?.headed ? 'live browser journey' : 'journey tests');
      }

      if (event.event_type === 'click_action' && event.payload?.selector) {
        setCurrentPhase(`clicking ${String(event.payload.selector)}`);
      }

      if (event.event_type === 'issue_found' && event.payload?.finding) {
        const f = event.payload.finding as Finding;
        setLiveFindings((prev) => mergeFinding(prev, f));
        setSelectedFinding((cur) => (cur?.id === f.id || !cur ? f : cur));
        setState((s) => {
          if (!s) return s;
          const exists = s.findings.some((x) => x.id === f.id);
          return {
            ...s,
            findings: exists ? s.findings.map((x) => (x.id === f.id ? f : x)) : [...s.findings, f],
          };
        });
      }

      if (event.event_type === 'screenshot_taken' || event.event_type === 'screenshot_saved') {
        const shot = (event.payload?.screenshot || event.payload?.screenshot_path) as string | undefined;
        if (shot) {
          setState((s) =>
            s
              ? {
                  ...s,
                  current_screenshot: shot,
                  current_viewport: (event.payload.viewport as string) || s.current_viewport,
                  current_page:
                    (event.payload.url as string) || (event.payload.page_url as string) || s.current_page,
                }
              : s,
          );
        }
      }

      if (event.event_type === 'evidence_progress' && event.payload?.finding_id) {
        const fid = event.payload.finding_id as string;
        const patch = (f: Finding): Finding => ({
          ...f,
          screenshot: (event.payload!.annotated_screenshot_path as string) || f.screenshot,
          annotated_screenshot_path: event.payload!.annotated_screenshot_path as string,
          screenshot_path: (event.payload!.screenshot_path as string) || f.screenshot_path,
        });
        const shot = (event.payload.annotated_screenshot_path || event.payload.screenshot_path) as
          | string
          | undefined;
        setLiveFindings((prev) => prev.map((f) => (f.id === fid ? patch(f) : f)));
        setState((s) => {
          if (!s) return s;
          return {
            ...s,
            findings: s.findings.map((f) => (f.id === fid ? patch(f) : f)),
            current_screenshot: shot || s.current_screenshot,
          };
        });
      }

      if (event.event_type === 'evidence_generated' && event.payload?.finding_id) {
        const fid = event.payload.finding_id as string;
        const patch = (f: Finding): Finding => ({
          ...f,
          screenshot: (event.payload!.annotated_screenshot_path as string) || f.screenshot,
          annotated_screenshot_path: event.payload!.annotated_screenshot_path as string,
          screenshot_path: (event.payload!.screenshot_path as string) || f.screenshot_path,
        });
        setLiveFindings((prev) => prev.map((f) => (f.id === fid ? patch(f) : f)));
        setState((s) => {
          if (!s) return s;
          return {
            ...s,
            findings: s.findings.map((f) => (f.id === fid ? patch(f) : f)),
          };
        });
      }

      if (
        event.event_type === 'ai_finding_review_completed' ||
        event.event_type === 'ai_finding_review_failed'
      ) {
        const fid = event.payload?.finding_id as string | undefined;
        if (fid) {
          const patch = (f: Finding): Finding => ({
            ...f,
            ai_verdict: (event.payload?.verdict as string) || f.ai_verdict,
            ai_confidence: (event.payload?.confidence as number) ?? f.ai_confidence,
            ai_status: event.event_type === 'ai_finding_review_completed' ? 'reviewed' : 'failed',
          });
          setLiveFindings((prev) => prev.map((f) => (f.id === fid ? patch(f) : f)));
          setState((s) => {
            if (!s) return s;
            return { ...s, findings: s.findings.map((f) => (f.id === fid ? patch(f) : f)) };
          });
        }
      }

      if (event.event_type === 'scan_completed' || event.event_type === 'scan_failed') {
        setRunning(false);
        setCurrentPhase('');
        refresh();
      }

      if (
        event.event_type === 'ai_review_completed' ||
        event.event_type === 'ai_review_partial' ||
        event.event_type === 'ai_review_failed' ||
        event.event_type === 'ai_review_unavailable'
      ) {
        const payload = event.payload as AIReviewSummary;
        setState((s) => (s ? { ...s, ai_review: payload } : s));
      }

      if (event.event_type === 'deployment_url_selected' || event.event_type === 'deployment_discovery_failed') {
        setState((s) =>
          s ? { ...s, deployment_discovery: event.payload as DeploymentDiscoverySummary } : s,
        );
      }
    },
    [setState, refresh],
  );

  useScanWebSocket(scanId, handleEvent);

  const polledFindings = state?.findings ?? [];
  const progress = state?.progress ?? EMPTY_PROGRESS;

  const dedupedFindings = useMemo(() => {
    const source = isScanning ? liveFindings : polledFindings.length ? polledFindings : liveFindings;
    const map = new Map<string, Finding>();
    for (const f of source) map.set(f.id, f);
    return Array.from(map.values()).sort((a, b) => {
      const sw = severityWeight(b.severity) - severityWeight(a.severity);
      if (sw !== 0) return sw;
      return (a.title || '').localeCompare(b.title || '');
    });
  }, [isScanning, liveFindings, polledFindings]);

  async function handleRun() {
    if (!target.trim()) return;
    setRunning(true);
    setScanStartedAt(Date.now());
    setEvents([]);
    setLiveFindings([]);
    setSelectedFinding(null);
    setScanId(null);
    setCurrentPhase('starting');
    try {
      const res = await startScan({
        mode,
        target: target.trim(),
        customInstructions: customInstructions.trim(),
        specialTests: [],
        viewportMode,
        headed,
      });
      setScanId(res.scan_id);
    } catch (err) {
      setRunning(false);
      setScanStartedAt(null);
      setCurrentPhase('');
      alert(String(err));
    }
  }

  const previewPage = selectedFinding?.page_url || state?.current_page || target.trim();
  const showCounts = !isScanning && scanPhase === 'done';

  const executiveSummary = (state?.qc_sections?.executive_summary ?? null) as Record<string, unknown> | null;
  const bucketedFindings = (state?.qc_sections?.bucketed_findings ?? null) as Record<string, Finding[]> | null;
  const productionCount =
    (executiveSummary?.production_defects as number | undefined) ??
    (showCounts ? dedupedFindings.length : 0);

  const stats = {
    raw: state?.raw_observation_count ?? 0,
    objective: productionCount,
    suppressed: state?.suppressed_duplicate_count ?? 0,
  };

  return (
    <div className="min-h-screen bg-background overflow-hidden">
      <AppHeader active="workspace" onNewScan={handleRun} />

      <SideNav
        active={activeTab}
        onSelect={setActiveTab}
        scanActive={isScanning}
        issueCount={productionCount}
        showIssueCount={showCounts}
      />

      <main className="ml-0 lg:ml-72 pt-16 h-screen flex flex-col min-h-0">
        <ScanToolbar
          url={target}
          scanning={isScanning}
          editable
          elapsed={elapsedLabel}
          statusPhase={scanPhase}
          currentPhase={currentPhase}
          onUrlChange={setTarget}
          onSubmitUrl={handleRun}
          onRefresh={refresh}
        />

        <ReleaseReadinessCards
          summary={executiveSummary as Parameters<typeof ReleaseReadinessCards>[0]['summary']}
          scanning={isScanning}
        />

        <div className="px-4 py-2 border-b border-white/5 bg-surface-container-lowest shrink-0">
          <ProgressCards progress={progress} />
        </div>

        {state?.ai_review && isAiReviewProblem(state.ai_review) && (
          <div
            className="mx-4 mt-2 px-4 py-2 bg-error-container/20 border border-error/30 rounded text-sm text-error shrink-0"
            role="alert"
          >
            AI review unavailable: {state.ai_review.error || state.ai_review.status}
          </div>
        )}

        <div className="flex flex-1 overflow-hidden min-h-0 pb-0 xl:pb-0">
          <aside className="hidden xl:flex w-80 flex-col border-r border-white/5 bg-surface-container-lowest shrink-0 min-h-0">
            <ScanConfig
              mode={mode}
              target={target}
              customInstructions={customInstructions}
              viewportMode={viewportMode}
              headed={headed}
              running={running}
              status={status}
              reportId={scanId}
              elapsed={elapsedLabel}
              stats={stats}
              onModeChange={setMode}
              onTargetChange={setTarget}
              onCustomInstructionsChange={setCustomInstructions}
              onViewportModeChange={setViewportMode}
              onHeadedChange={setHeaded}
              onRun={handleRun}
            />
            <div className="flex-1 min-h-0 overflow-hidden flex flex-col">
              {activeTab === 'issues' && (
                <FindingsPanel
                  findings={dedupedFindings}
                  bucketed={bucketedFindings}
                  selectedId={selectedFinding?.id}
                  scanning={isScanning}
                  onSelect={(f) => setSelectedFinding(f)}
                />
              )}
              {activeTab === 'console' && <ConsolePanel logs={state?.console_logs ?? []} />}
              {activeTab !== 'issues' && activeTab !== 'console' && (
                <QCSectionsPanel
                  activeSection={activeTab}
                  journeyResults={state?.journey_results}
                  lighthouseResults={state?.lighthouse_results}
                  browserMatrix={state?.browser_matrix}
                  deviceMatrix={state?.device_matrix}
                  accessibilitySummary={state?.accessibility_summary}
                  securitySummary={state?.security_summary}
                  contentSummary={state?.content_summary}
                  visualSuggestions={state?.visual_suggestions}
                  diagnosticFindings={state?.diagnostic_findings}
                  rawObservations={state?.raw_observation_findings}
                  contentFindings={state?.content_findings}
                  rawObservationCount={state?.raw_observation_count}
                />
              )}
            </div>
          </aside>

          <div className="flex-1 flex flex-col min-w-0 min-h-0 bg-surface-dim p-4 lg:p-6 overflow-hidden">
            <div className="mb-4 flex items-center justify-between shrink-0">
              <div className="flex items-center gap-3">
                <h3 className="label-caps text-primary">EVIDENCE VIEWER</h3>
                <span className="text-[10px] font-mono text-on-surface-variant bg-surface-container px-2 py-0.5 rounded">
                  Screenshot-based
                </span>
              </div>
              {showCounts && productionCount > 0 && (
                <span className="label-caps text-[10px] text-error bg-error-container/20 px-2 py-0.5 border border-error/20 rounded">
                  {productionCount} PRODUCTION DEFECT{productionCount === 1 ? '' : 'S'}
                </span>
              )}
              {isScanning && (
                <span className="label-caps text-[10px] text-primary bg-primary/10 px-2 py-0.5 border border-primary/20 rounded animate-pulse">
                  LIVE
                </span>
              )}
            </div>
            <div className="flex-1 glass-panel rounded-xl overflow-hidden relative shadow-2xl min-h-0 flex flex-col">
              {isScanning && <div className="scan-line pointer-events-none" />}
              {selectedFinding && (
                <div className="absolute top-4 left-4 z-10 bg-black/80 backdrop-blur px-3 py-1.5 rounded border border-primary/20 flex items-center gap-2 pointer-events-none">
                  <span className="w-1.5 h-1.5 rounded-full bg-primary animate-ping" />
                  <span className="font-mono text-[11px] text-primary">EVIDENCE_ATTACHED</span>
                </div>
              )}
              <EvidenceViewer
                finding={selectedFinding}
                scanScreenshot={state?.current_screenshot}
                pageUrl={previewPage}
                scanning={isScanning}
                currentAction={state?.current_action || currentPhase}
              />
            </div>
            {scanId && scanPhase === 'done' && (
              <button
                type="button"
                onClick={() => navigate(`/reports?id=${scanId}`)}
                className="mt-4 w-full py-2 border border-primary/30 text-primary label-caps rounded hover:bg-primary/10 transition-colors shrink-0"
              >
                Open Full Report Dashboard →
              </button>
            )}
          </div>

          <aside className="hidden lg:flex w-96 border-l border-white/5 bg-surface-container-lowest flex-col shrink-0 min-h-0 overflow-hidden">
            <div className="flex flex-col flex-1 min-h-0 overflow-hidden">
              <Timeline events={events} scanning={isScanning} showEventCount={showCounts} />
            </div>
            <div className="shrink-0 max-h-[38%] min-h-[120px] overflow-y-auto custom-scrollbar border-t border-white/5">
              <FixDetailsPanel finding={selectedFinding} reportId={scanId} />
            </div>
          </aside>
        </div>
      </main>

      <div className="xl:hidden fixed bottom-0 left-0 right-0 p-3 bg-surface-container-lowest border-t border-white/5 z-50 max-h-[40vh] overflow-y-auto custom-scrollbar">
        <ScanConfig
          mode={mode}
          target={target}
          customInstructions={customInstructions}
          viewportMode={viewportMode}
          headed={headed}
          running={running}
          status={status}
          reportId={scanId}
          elapsed={elapsedLabel}
          stats={stats}
          onModeChange={setMode}
          onTargetChange={setTarget}
          onCustomInstructionsChange={setCustomInstructions}
          onViewportModeChange={setViewportMode}
          onHeadedChange={setHeaded}
          onRun={handleRun}
        />
      </div>
    </div>
  );
}

function severityWeight(s: string): number {
  return { CRITICAL: 5, HIGH: 4, MEDIUM: 3, LOW: 2, INFO: 1 }[s] ?? 0;
}

function isAiReviewProblem(review: AIReviewSummary): boolean {
  return ['failed', 'unavailable', 'model_missing'].includes(review.status ?? '');
}
