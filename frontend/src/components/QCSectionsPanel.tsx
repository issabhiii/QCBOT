interface Props {
  journeyResults?: Array<Record<string, unknown>>;
  lighthouseResults?: Array<Record<string, unknown>>;
  browserMatrix?: Array<Record<string, unknown>>;
  deviceMatrix?: Array<Record<string, unknown>>;
  accessibilitySummary?: Record<string, unknown>;
  securitySummary?: Record<string, unknown>;
  contentSummary?: Record<string, unknown>;
  visualSuggestions?: Array<Record<string, unknown>>;
  diagnosticFindings?: Array<Record<string, unknown>>;
  rawObservations?: Array<Record<string, unknown>>;
  contentFindings?: Array<Record<string, unknown>>;
  rawObservationCount?: number;
  activeSection: string;
}

export function QCSectionsPanel({
  journeyResults = [],
  lighthouseResults = [],
  browserMatrix = [],
  deviceMatrix = [],
  accessibilitySummary = {},
  securitySummary = {},
  contentSummary = {},
  visualSuggestions = [],
  diagnosticFindings = [],
  rawObservations = [],
  contentFindings = [],
  rawObservationCount = 0,
  activeSection,
}: Props) {
  if (activeSection === 'journeys') {
    return (
      <section className="panel qc-section">
        <h2>Journey Tests</h2>
        {journeyResults.length === 0 ? (
          <p className="qc-empty">Add special tests in the scan bar to run plain-English journey checks.</p>
        ) : (
          journeyResults.map((j, i) => (
            <div key={i} className={`journey-card journey-${j.status as string}`}>
              <div className="journey-status">{(j.status as string)?.toUpperCase()}</div>
              <div className="journey-text">{j.test as string}</div>
              {Array.isArray(j.steps_executed) && (
                <ol className="journey-steps">
                  {(j.steps_executed as string[]).map((s, k) => <li key={k}>{s}</li>)}
                </ol>
              )}
              {j.failure_reason != null && <p className="journey-fail">{String(j.failure_reason)}</p>}
            </div>
          ))
        )}
      </section>
    );
  }

  if (activeSection === 'lighthouse') {
    return (
      <section className="panel qc-section">
        <h2>Lighthouse</h2>
        {lighthouseResults.length === 0 ? (
          <p className="qc-empty">Lighthouse audits run when npx is available.</p>
        ) : (
          lighthouseResults.map((lh, i) => (
            <div key={i} className="lighthouse-card">
              <h3>{String(lh.device || 'desktop')} — {String(lh.status)}</h3>
              {lh.scores != null && (
                <div className="lh-scores">
                  {Object.entries(lh.scores as Record<string, number>).map(([k, v]) => (
                    <div key={k} className="lh-score">
                      <span>{k}</span>
                      <strong>{v}</strong>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </section>
    );
  }

  if (activeSection === 'matrix') {
    return (
      <section className="panel qc-section">
        <h2>Browser & Device Matrix</h2>
        <h3>Browsers</h3>
        {browserMatrix.map((b, i) => (
          <div key={i} className="matrix-row">{String(b.browser)} — {String(b.url)} — {String(b.status)}</div>
        ))}
        <h3>Devices</h3>
        {deviceMatrix.map((d, i) => (
          <div key={i} className="matrix-row">{String(d.device)} — {String(d.status)}{d.horizontal_overflow ? ' ⚠ overflow' : ''}</div>
        ))}
      </section>
    );
  }

  if (activeSection === 'accessibility') {
    const byImpact = (accessibilitySummary.by_impact || {}) as Record<string, number>;
    return (
      <section className="panel qc-section">
        <h2>Accessibility Summary</h2>
        <p>Engine: {String(accessibilitySummary.wcag_engine || 'unknown')}</p>
        <p>Total violations: {Number(accessibilitySummary.total_violations || 0)}</p>
        <ul>
          {Object.entries(byImpact).map(([k, v]) => (
            <li key={k}>{k}: {v}</li>
          ))}
        </ul>
      </section>
    );
  }

  if (activeSection === 'security') {
    return (
      <section className="panel qc-section">
        <h2>Passive Security Exposure</h2>
        <p>Findings: {Number(securitySummary.total_findings || 0)}</p>
        <p>Critical: {Number(securitySummary.critical || 0)} | High: {Number(securitySummary.high || 0)}</p>
      </section>
    );
  }

  if (activeSection === 'diagnostics') {
    return (
      <section className="panel qc-section diagnostics-panel">
        <h2>Diagnostics</h2>
        <p className="qc-hint">Lighthouse scores, security headers, and low-confidence signals — not counted as objective issues.</p>

        <h3>Lighthouse</h3>
        {lighthouseResults.length === 0 ? (
          <p className="qc-empty">No Lighthouse data.</p>
        ) : (
          lighthouseResults.map((lh, i) => (
            <div key={i} className="lighthouse-card">
              <h4>{String(lh.device || 'desktop')} — {String(lh.status)}</h4>
              {lh.scores != null && (
                <div className="lh-scores">
                  {Object.entries(lh.scores as Record<string, number>).map(([k, v]) => (
                    <div key={k} className="lh-score"><span>{k}</span><strong>{v}</strong></div>
                  ))}
                </div>
              )}
            </div>
          ))
        )}

        <h3>Browser / Device Matrix</h3>
        {browserMatrix.map((b, i) => (
          <div key={`b-${i}`} className="matrix-row">{String(b.browser)} — {String(b.status)}</div>
        ))}
        {deviceMatrix.map((d, i) => (
          <div key={`d-${i}`} className="matrix-row">{String(d.device)} — {String(d.status)}</div>
        ))}

        <h3>Other Diagnostics ({diagnosticFindings.length})</h3>
        {diagnosticFindings.length === 0 ? (
          <p className="qc-empty">None.</p>
        ) : (
          diagnosticFindings.slice(0, 40).map((f, i) => (
            <div key={i} className="diag-card">
              <span className={`sev-badge sev-${String(f.severity || 'LOW')}`}>{String(f.severity)}</span>
              <strong>{String(f.title)}</strong>
              <p>{String(f.description || '')}</p>
            </div>
          ))
        )}

        {visualSuggestions.length > 0 && (
          <>
            <h3>Visual Suggestions</h3>
            {visualSuggestions.map((s, i) => (
              <div key={i} className="suggestion-card">
                <strong>{String(s.title)}</strong>
                <p>{String(s.description)}</p>
              </div>
            ))}
          </>
        )}
      </section>
    );
  }

  if (activeSection === 'raw') {
    const total = rawObservationCount || rawObservations.length;
    return (
      <section className="panel qc-section raw-panel">
        <h2>Raw Observations</h2>
        <p className="qc-hint">{total} raw observations detected. Collapsed by default — not counted in the objective issue headline.</p>
        {rawObservations.length === 0 ? (
          <p className="qc-empty">No raw observations stored.</p>
        ) : (
          <details className="raw-collapse">
            <summary>Show raw observations ({rawObservations.length} samples)</summary>
            {rawObservations.slice(0, 50).map((f, i) => (
              <div key={i} className="raw-row">
                <span className="raw-type">{String(f.type)}</span>
                <span>{String(f.title)}</span>
              </div>
            ))}
          </details>
        )}
      </section>
    );
  }

  if (activeSection === 'content') {
    const categories = (contentSummary.categories || {}) as Record<string, Array<Record<string, string>>>;
    const spelling = categories.spelling || [];
    const placeholder = categories.placeholder || [];
    const copyQuality = categories.copy_quality || [];
    const emptyElements = categories.empty_elements || [];
    const suggestions = (contentSummary.suggestions || []) as Array<Record<string, string>>;

    return (
      <section className="panel qc-section content-qa-panel">
        <h2>Content QA</h2>
        <p className="qc-hint">Spelling and placeholder suggestions — labeled needs human review unless high confidence.</p>

        {contentFindings.length > 0 && (
          <>
            <h3>Flagged Content ({contentFindings.length})</h3>
            {contentFindings.slice(0, 20).map((f, i) => (
              <div key={i} className="content-card">
                <strong>{String(f.title)}</strong>
                <span className="conf-low"> needs review</span>
                <p>{String(f.description)}</p>
              </div>
            ))}
          </>
        )}

        <h3>Spelling Issues</h3>
        {spelling.length === 0 ? (
          <p className="qc-empty">No high-confidence spelling issues.</p>
        ) : (
          spelling.map((item, i) => (
            <div key={i} className="content-card">
              <div className="content-page">{item.page_url || item.title}</div>
              <p>{item.description}</p>
            </div>
          ))
        )}

        <h3>Placeholder Text</h3>
        {placeholder.length === 0 ? (
          <p className="qc-empty">None detected.</p>
        ) : (
          placeholder.map((item, i) => (
            <div key={i} className="content-card">
              <strong>{item.title}</strong>
              <p>{item.description}</p>
            </div>
          ))
        )}

        <h3>Copy Quality</h3>
        {copyQuality.length === 0 ? (
          <p className="qc-empty">None detected.</p>
        ) : (
          copyQuality.map((item, i) => (
            <div key={i} className="content-card">
              <strong>{item.title}</strong>
              <p>{item.description}</p>
            </div>
          ))
        )}

        <h3>Empty Elements</h3>
        {emptyElements.length === 0 ? (
          <p className="qc-empty">None detected.</p>
        ) : (
          emptyElements.map((item, i) => (
            <div key={i} className="content-card">
              <strong>{item.title}</strong>
              <p>{item.description}</p>
            </div>
          ))
        )}

        {suggestions.length > 0 && (
          <>
            <h3>Content Suggestions</h3>
            <p className="qc-hint">Low-confidence — needs human review.</p>
            <ul className="content-suggestions-list">
              {suggestions.map((s, i) => (
                <li key={i}>
                  {s.word} → {s.suggestion} <span className="conf-low">(uncertain)</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    );
  }

  if (activeSection === 'suggestions') {
    return (
      <section className="panel qc-section">
        <h2>Visual Suggestions</h2>
        <p className="qc-hint">Subjective layout observations — not counted as objective defects.</p>
        {visualSuggestions.map((s, i) => (
          <div key={i} className="suggestion-card">
            <strong>{String(s.title)}</strong>
            <p>{String(s.description)}</p>
          </div>
        ))}
      </section>
    );
  }

  return null;
}
