import { useMemo, useState } from 'react';
import type { Finding } from '../types';
import { screenshotUrl } from '../utils/screenshots';

interface Props {
  finding: Finding | null;
  scanScreenshot?: string;
  pageUrl?: string;
  scanning?: boolean;
  currentAction?: string;
}

export function EvidenceViewer({ finding, scanScreenshot, pageUrl, scanning, currentAction }: Props) {
  const [showOriginal, setShowOriginal] = useState(false);

  const annotated = finding?.annotated_screenshot_path
    || (finding?.evidence?.annotated_screenshot_path as string | undefined)
    || finding?.screenshot;
  const original = finding?.screenshot_path
    || (finding?.evidence?.screenshot_path as string | undefined)
    || annotated;

  const displayPath = showOriginal ? original : annotated || scanScreenshot;
  const imgSrc = screenshotUrl(displayPath);
  const hasBoth = Boolean(original && annotated && original !== annotated);

  const meta = useMemo(() => ({
    url: finding?.page_url || pageUrl,
    browser: finding?.browser || (finding?.evidence?.browser as string) || 'chromium',
    device: finding?.device || (finding?.evidence?.device as string) || finding?.viewport,
    viewport: finding?.viewport || (finding?.evidence?.viewport as string),
  }), [finding, pageUrl]);

  return (
    <section className="panel evidence-viewer flex-1 flex flex-col min-h-0 border-0 bg-transparent">
      <div className="panel-header">
        <h2>Evidence Viewer</h2>
        {hasBoth && (
          <div className="evidence-toggle">
            <button
              type="button"
              className={!showOriginal ? 'active' : ''}
              onClick={() => setShowOriginal(false)}
            >
              Annotated
            </button>
            <button
              type="button"
              className={showOriginal ? 'active' : ''}
              onClick={() => setShowOriginal(true)}
            >
              Original
            </button>
          </div>
        )}
      </div>

      {!finding && !imgSrc && (
        <div className="evidence-empty">
          <div className="evidence-empty-icon" aria-hidden>{scanning ? '🔄' : '📸'}</div>
          {scanning ? (
            <>
              <p>Agent is exploring the site in a headless browser…</p>
              <p className="muted">
                {currentAction || 'Capturing pages — screenshots appear here as they are taken.'}
              </p>
              <p className="muted">There is no live mouse cursor — this viewer shows captured screenshots only.</p>
            </>
          ) : (
            <>
              <p>Select a finding to view screenshot evidence.</p>
              <p className="muted">No live website rendering — evidence is captured during the scan.</p>
            </>
          )}
        </div>
      )}

      {meta.url && (
        <div className="evidence-meta-bar">
          <span className="evidence-meta-item" title={meta.url}>
            <strong>URL</strong> {shortUrl(meta.url)}
          </span>
          {meta.browser && (
            <span className="evidence-meta-item"><strong>Browser</strong> {meta.browser}</span>
          )}
          {meta.device && (
            <span className="evidence-meta-item"><strong>Device</strong> {meta.device}</span>
          )}
          {meta.viewport && meta.viewport !== meta.device && (
            <span className="evidence-meta-item"><strong>Viewport</strong> {meta.viewport}</span>
          )}
        </div>
      )}

      <div className="evidence-frame">
        {imgSrc ? (
          <img
            src={imgSrc}
            alt={finding ? `Evidence: ${finding.title}` : 'Scan screenshot'}
            className="evidence-img"
          />
        ) : finding ? (
          <div className="evidence-empty inline">
            <p>No screenshot captured for this finding.</p>
          </div>
        ) : scanScreenshot ? null : (
          <div className="evidence-empty inline">
            <p>Evidence screenshots appear here as issues are recorded.</p>
          </div>
        )}
      </div>

      {finding?.selector && (
        <div className="evidence-selector">
          <strong>Element</strong> <code>{finding.selector}</code>
        </div>
      )}
    </section>
  );
}

function shortUrl(url: string): string {
  try {
    const u = new URL(url);
    return u.hostname + u.pathname;
  } catch {
    return url;
  }
}
