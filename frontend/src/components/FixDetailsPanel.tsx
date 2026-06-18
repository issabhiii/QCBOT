import { useEffect, useState } from 'react';

import type { Finding } from '../types';

import { fetchSource } from '../hooks/useScanWebSocket';

import { screenshotUrl } from '../utils/screenshots';



interface Props {

  finding: Finding | null;

  reportId: string | null;

}



export function FixDetailsPanel({ finding, reportId }: Props) {

  const [sourceCode, setSourceCode] = useState<string | null>(null);



  useEffect(() => {

    setSourceCode(null);

    if (!finding?.likely_file || !reportId) return;

    fetchSource(reportId, finding.likely_file)

      .then(setSourceCode)

      .catch(() => setSourceCode(null));

  }, [finding?.id, finding?.likely_file, reportId]);



  if (!finding) {

    return (

      <aside className="panel details-panel empty-details">

        <div className="empty-details-icon" aria-hidden>🔍</div>

        <p>Select a finding to inspect screenshot evidence, reproduction steps, and suggested fixes.</p>

        <p className="muted">Reports work offline — no live website required.</p>

      </aside>

    );

  }



  const snippet = finding.source_snippet || finding.evidence?.source_snippet;

  const reproduction =

    finding.reproduction_steps

    || (finding.evidence?.reproduction_steps as string[] | undefined)

    || (finding.failure_recording?.reproduction_steps as string[] | undefined)

    || (finding.failure_recording?.steps as string[] | undefined);

  const consoleCtx =

    finding.console_context

    || (finding.evidence?.console_context as Finding['console_context'])

    || (finding.failure_recording?.console_context as Finding['console_context']);

  const networkCtx =

    finding.network_context

    || (finding.evidence?.network_context as Finding['network_context'])

    || (finding.failure_recording?.network_context as Finding['network_context']);



  const annotatedUrl = screenshotUrl(

    finding.annotated_screenshot_path

    || finding.evidence?.annotated_screenshot_path

    || finding.screenshot,

  );

  const originalUrl = screenshotUrl(

    finding.screenshot_path || finding.evidence?.screenshot_path,

  );

  const beforeUrl = screenshotUrl(

    (finding.failure_recording?.before_screenshot_path as string)

    || (finding.failure_recording?.before_screenshot as string),

  );

  const afterUrl = screenshotUrl(

    (finding.failure_recording?.after_screenshot_path as string)

    || (finding.failure_recording?.after_screenshot as string),

  );



  return (

    <aside className="panel details-panel">

      <div className="panel-header">

        <h2>Finding Details</h2>

        <span className={`sev-badge sev-${finding.severity}`}>{finding.severity}</span>

      </div>



      <section className="detail-block">

        <h3>{finding.title}</h3>

        <p className="detail-type">
          {finding.release_bucket ? `${formatBucket(finding.release_bucket)} · ` : ''}
          {finding.type}
          {finding.qc_priority ? ` · ${finding.qc_priority}` : ''}
        </p>
        {finding.impact_summary && <p className="impact-summary">{finding.impact_summary}</p>}

        <p>{finding.description}</p>

      </section>



      {(annotatedUrl || originalUrl) && (

        <section className="detail-block evidence-block">

          <h4>Evidence</h4>

          {annotatedUrl && (

            <a href={annotatedUrl} target="_blank" rel="noreferrer" className="evidence-thumb-link">

              <img src={annotatedUrl} alt="Annotated evidence" className="evidence-thumb" />

              <span>Annotated screenshot</span>

            </a>

          )}

          {originalUrl && originalUrl !== annotatedUrl && (

            <a href={originalUrl} target="_blank" rel="noreferrer" className="evidence-thumb-link secondary">

              <img src={originalUrl} alt="Original screenshot" className="evidence-thumb" />

              <span>Original screenshot</span>

            </a>

          )}

          <div className="evidence-facts">

            {finding.page_url && <p><strong>URL</strong> <span className="break-all">{finding.page_url}</span></p>}

            {(finding.browser || finding.evidence?.browser) && (

              <p><strong>Browser</strong> {String(finding.browser || finding.evidence?.browser)}</p>

            )}

            {(finding.device || finding.evidence?.device) && (

              <p><strong>Device</strong> {String(finding.device || finding.evidence?.device)}</p>

            )}

            {finding.viewport && <p><strong>Viewport</strong> {finding.viewport}</p>}

            {finding.selector && <p><strong>Selector</strong> <code>{finding.selector}</code></p>}

          </div>

        </section>

      )}



      {reproduction && reproduction.length > 0 && (

        <section className="detail-block">

          <h4>Reproduction Steps</h4>

          <ol className="repro-steps">

            {reproduction.map((step, i) => (

              <li key={i}>{step}</li>

            ))}

          </ol>

        </section>

      )}



      {consoleCtx && consoleCtx.length > 0 && (

        <section className="detail-block">

          <h4>Console Context</h4>

          <div className="context-log">

            {consoleCtx.map((msg, i) => (

              <div key={i} className={`log-line level-${msg.level}`}>

                <span className="log-level">{msg.level}</span>

                <span className="log-text">{msg.text}</span>

              </div>

            ))}

          </div>

        </section>

      )}



      {networkCtx && networkCtx.length > 0 && (

        <section className="detail-block">

          <h4>Network Context</h4>

          <table className="context-table">

            <thead>

              <tr><th>Status</th><th>URL</th></tr>

            </thead>

            <tbody>

              {networkCtx.map((req, i) => (

                <tr key={i}>

                  <td className={req.status && req.status >= 400 ? 'status-bad' : ''}>{req.status ?? '—'}</td>

                  <td className="break-all">{req.url}</td>

                </tr>

              ))}

            </tbody>

          </table>

        </section>

      )}



      {(beforeUrl || afterUrl) && (

        <section className="detail-block">

          <h4>Failure Recording</h4>

          <div className="failure-shots">

            {beforeUrl && (

              <figure>

                <img src={beforeUrl} alt="Before failure" />

                <figcaption>Before</figcaption>

              </figure>

            )}

            {afterUrl && (

              <figure>

                <img src={afterUrl} alt="After failure" />

                <figcaption>After</figcaption>

              </figure>

            )}

          </div>

        </section>

      )}



      {finding.root_cause && (

        <section className="detail-block">

          <h4>Root cause</h4>

          <p>{finding.root_cause}</p>

        </section>

      )}



      {(finding.suggested_fix || finding.recommendation) && (

        <section className="detail-block fix-block">

          <h4>Suggested fix</h4>

          <p>{finding.suggested_fix || finding.recommendation}</p>

        </section>

      )}



      {finding.improved_fix && (

        <section className="detail-block ai-improved">

          <h4>AI-improved fix</h4>

          <p>{finding.improved_fix}</p>

        </section>

      )}



      {finding.before_after_example && (

        <section className="detail-block">

          <h4>Before / After</h4>

          <pre className="code-block">{finding.before_after_example}</pre>

        </section>

      )}



      <section className="detail-block">

        <h4>Source Attribution</h4>

        {finding.likely_file ? (

          <>

            <p><strong>File:</strong> {finding.likely_file}</p>

            {finding.likely_line && <p><strong>Line:</strong> {finding.likely_line}</p>}

            {finding.likely_component && <p><strong>Component:</strong> {finding.likely_component}</p>}

            {finding.attribution_confidence != null && (

              <p><strong>Confidence:</strong> {(finding.attribution_confidence * 100).toFixed(0)}%</p>

            )}

          </>

        ) : (

          <p className="muted">Source attribution unavailable in URL-only mode or no confident match found.</p>

        )}

      </section>



      {(snippet || sourceCode) && (

        <section className="detail-block">

          <h4>Source</h4>

          <pre className="code-block source-code">

            {(snippet as { code?: string })?.code || sourceCode}

          </pre>

        </section>

      )}



      {finding.ai_status === 'failed' && (

        <section className="detail-block ai-failed-block">

          <h4>AI Verification</h4>

          <p className="ai-failed-msg">AI review failed for this finding.</p>

          {finding.ai_reason && <p>{finding.ai_reason}</p>}

        </section>

      )}



      {finding.ai_status === 'reviewed' && finding.ai_verdict && (

        <section className="detail-block">

          <h4>AI Verification</h4>

          <p>

            <strong>Verdict:</strong>{' '}

            {finding.ai_verdict === 'real'

              ? 'Verified real'

              : finding.ai_verdict === 'likely_false_positive'

                ? 'Likely false positive'

                : 'Needs review'}

          </p>

          {finding.ai_confidence != null && (

            <p><strong>Confidence:</strong> {(finding.ai_confidence * 100).toFixed(0)}%</p>

          )}

          {finding.ai_reason && <p>{finding.ai_reason}</p>}

        </section>

      )}

    </aside>

  );

}

function formatBucket(bucket: string): string {
  return bucket.replace(/_/g, ' ');
}


