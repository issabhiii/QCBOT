import { useMemo, useState } from 'react';
import type { Finding } from '../types';
import { screenshotUrl } from '../utils/screenshots';

export type BucketFilter =
  | 'production_defect'
  | 'business_risk'
  | 'accessibility'
  | 'compliance'
  | 'all';

interface BucketedFindings {
  production_defects?: Finding[];
  business_risks?: Finding[];
  accessibility_findings?: Finding[];
  compliance_notes?: Finding[];
}

interface Props {
  findings: Finding[];
  bucketed?: BucketedFindings | null;
  selectedId?: string;
  scanning?: boolean;
  onSelect: (f: Finding) => void;
}

const SEVERITIES = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'];

const BUCKET_LABELS: Record<BucketFilter, string> = {
  production_defect: 'Production',
  business_risk: 'Business',
  accessibility: 'Accessibility',
  compliance: 'Compliance',
  all: 'All',
};

export function FindingsPanel({ findings, bucketed, selectedId, scanning, onSelect }: Props) {
  const [search, setSearch] = useState('');
  const [severityFilter, setSeverityFilter] = useState<Set<string>>(new Set());
  const [bucketFilter, setBucketFilter] = useState<BucketFilter>('production_defect');
  const [expanded, setExpanded] = useState<string | null>(null);

  const sourceFindings = useMemo(() => {
    if (!bucketed || scanning) return findings;
    switch (bucketFilter) {
      case 'business_risk':
        return bucketed.business_risks ?? [];
      case 'accessibility':
        return bucketed.accessibility_findings ?? [];
      case 'compliance':
        return bucketed.compliance_notes ?? [];
      case 'all':
        return [
          ...(bucketed.production_defects ?? findings),
          ...(bucketed.business_risks ?? []),
          ...(bucketed.accessibility_findings ?? []),
          ...(bucketed.compliance_notes ?? []),
        ];
      default:
        return findings;
    }
  }, [findings, bucketed, bucketFilter, scanning]);

  const filtered = useMemo(() => {
    return sourceFindings.filter((f) => {
      if (f.type === 'visual_suggestion') return false;
      if (severityFilter.size && !severityFilter.has(f.severity)) return false;
      if (search) {
        const q = search.toLowerCase();
        const hay = `${f.title} ${f.description} ${f.page_url ?? ''} ${f.release_bucket ?? ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [sourceFindings, search, severityFilter]);

  function toggleSeverity(s: string) {
    setSeverityFilter((prev) => {
      const next = new Set(prev);
      if (next.has(s)) next.delete(s);
      else next.add(s);
      return next;
    });
  }

  const panelTitle =
    bucketFilter === 'production_defect' ? 'Production Defects' : `${BUCKET_LABELS[bucketFilter]} Findings`;

  return (
    <aside className="panel findings-panel">
      <div className="panel-header">
        <h2>{panelTitle}</h2>
        {!scanning && <span className="count-badge">{filtered.length}</span>}
        {scanning && <span className="count-badge scanning-pulse">…</span>}
      </div>

      {bucketed && !scanning && (
        <div className="filter-row bucket-row">
          {(Object.keys(BUCKET_LABELS) as BucketFilter[]).map((b) => (
            <button
              key={b}
              type="button"
              className={`filter-chip ${bucketFilter === b ? 'on' : ''}`}
              onClick={() => setBucketFilter(b)}
            >
              {BUCKET_LABELS[b]}
            </button>
          ))}
        </div>
      )}

      <input
        className="search-input"
        placeholder="Search findings…"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />

      <div className="filter-row">
        {SEVERITIES.map((s) => (
          <button
            key={s}
            type="button"
            className={`filter-chip sev-${s} ${severityFilter.has(s) ? 'on' : ''}`}
            onClick={() => toggleSeverity(s)}
          >
            {s}
          </button>
        ))}
      </div>

      <div className="findings-list">
        {filtered.length === 0 && (
          <p className="empty-msg">
            {scanning
              ? 'Testing pages… findings appear here as they are discovered.'
              : 'No findings in this category.'}
          </p>
        )}
        {filtered.map((f) => {
          const thumb = screenshotUrl(
            f.annotated_screenshot_path || f.evidence?.annotated_screenshot_path || f.screenshot,
          );
          const pagesCount = f.affected_pages?.length ?? (f.page_url ? 1 : 0);
          return (
            <article
              key={f.id}
              className={`finding-card sev-border-${f.severity} ${selectedId === f.id ? 'selected' : ''} ${f.ai_verdict === 'likely_false_positive' ? 'fp-dimmed' : ''}`}
              onClick={() => {
                onSelect(f);
                setExpanded(expanded === f.id ? null : f.id);
              }}
            >
              <div className="finding-card-row">
                {thumb && (
                  <div className="finding-thumb-wrap">
                    <img src={thumb} alt="" className="finding-thumb" />
                  </div>
                )}
                <div className="finding-card-body">
                  <div className="finding-card-head">
                    <span className={`sev-badge sev-${f.severity}`}>{f.severity}</span>
                    {f.release_bucket && (
                      <span className="bucket-badge">{formatBucket(f.release_bucket)}</span>
                    )}
                    {f.ai_status === 'failed' && (
                      <span className="ai-badge ai-failed">AI review failed</span>
                    )}
                    {f.ai_status === 'reviewed' && f.ai_verdict && (
                      <span className={`ai-badge ai-${f.ai_verdict}`}>
                        {f.ai_verdict === 'real'
                          ? '✅ Verified real'
                          : f.ai_verdict === 'likely_false_positive'
                            ? '🟣 Likely false positive'
                            : '⚠️ Needs review'}
                      </span>
                    )}
                  </div>
                  <h3>{f.title}</h3>
                  <div className="finding-meta">
                    <span>{f.type}</span>
                    {f.occurrences && f.occurrences > 1 && (
                      <span>
                        ×{f.occurrences}
                        {pagesCount > 1 ? ` · ${pagesCount} pages` : ''}
                      </span>
                    )}
                  </div>
                  {f.page_url && <div className="finding-page">{shortUrl(f.page_url)}</div>}
                  {expanded === f.id && (
                    <p className="finding-desc">{f.impact_summary || f.description}</p>
                  )}
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </aside>
  );
}

function formatBucket(bucket: string): string {
  return bucket.replace(/_/g, ' ');
}

function shortUrl(url: string): string {
  try {
    const u = new URL(url);
    return u.pathname || '/';
  } catch {
    return url;
  }
}
