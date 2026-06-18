import { useMemo, useState } from 'react';

export interface ConsoleLog {
  level: string;
  text: string;
  location?: string;
  page_url?: string;
}

interface Props {
  logs: ConsoleLog[];
}

export function ConsolePanel({ logs }: Props) {
  const [levelFilter, setLevelFilter] = useState<string>('all');
  const [pageFilter, setPageFilter] = useState<string>('all');

  const pages = useMemo(
    () => Array.from(new Set(logs.map((l) => l.page_url).filter(Boolean))),
    [logs],
  );

  const filtered = useMemo(() => {
    return logs.filter((l) => {
      if (levelFilter !== 'all' && l.level !== levelFilter) return false;
      if (pageFilter !== 'all' && l.page_url !== pageFilter) return false;
      return true;
    });
  }, [logs, levelFilter, pageFilter]);

  return (
    <section className="panel console-panel">
      <div className="panel-header">
        <h2>Console Logs</h2>
        <span className="panel-meta">{filtered.length} messages</span>
      </div>
      <div className="console-filters">
        <select value={levelFilter} onChange={(e) => setLevelFilter(e.target.value)} aria-label="Filter by level">
          <option value="all">All levels</option>
          <option value="error">Error</option>
          <option value="warning">Warning</option>
          <option value="info">Info</option>
          <option value="debug">Debug</option>
        </select>
        <select value={pageFilter} onChange={(e) => setPageFilter(e.target.value)} aria-label="Filter by page">
          <option value="all">All pages</option>
          {pages.map((p) => (
            <option key={p} value={p}>{p}</option>
          ))}
        </select>
      </div>
      <div className="console-stream">
        {filtered.length === 0 ? (
          <p className="console-empty">Console messages appear here during scanning.</p>
        ) : (
          filtered.map((log, i) => (
            <div key={i} className={`console-line console-${log.level}`}>
              <span className="console-level">[{log.level}]</span>
              <span className="console-text">{log.text}</span>
              {log.location && <span className="console-loc">{log.location}</span>}
            </div>
          ))
        )}
      </div>
    </section>
  );
}
