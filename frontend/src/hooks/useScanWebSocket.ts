import { useCallback, useEffect, useRef, useState } from 'react';
import type { ScanEvent, ScanState } from '../types';

export interface ScanLaunchOptions {
  mode: 'url' | 'github';
  target: string;
  specialTests?: string[];
  customInstructions?: string;
  viewportMode?: 'desktop' | 'mobile';
  headed?: boolean;
}

export function useScanWebSocket(scanId: string | null, onEvent: (e: ScanEvent) => void) {
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!scanId) return;

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${protocol}//${window.location.host}/ws/scan/${scanId}`);
    wsRef.current = ws;

    ws.onmessage = (msg) => {
      try {
        const event = JSON.parse(msg.data) as ScanEvent;
        onEvent(event);
      } catch {
        /* ignore */
      }
    };

    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [scanId, onEvent]);
}

export async function startScan(options: ScanLaunchOptions) {
  const {
    mode,
    target,
    specialTests = [],
    customInstructions = '',
    viewportMode = 'desktop',
    headed,
  } = options;

  const res = await fetch('/scan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      mode,
      target,
      special_tests: specialTests,
      custom_instructions: customInstructions,
      viewport_mode: viewportMode,
      headed,
    }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json() as Promise<{
    scan_id: string;
    report_id: string;
    status: string;
    events_url: string;
  }>;
}

export async function fetchScan(scanId: string, includeEvents = true): Promise<ScanState> {
  const qs = includeEvents ? '' : '?include_events=false';
  const res = await fetch(`/scan/${scanId}${qs}`);
  if (!res.ok) throw new Error('Scan not found');
  return res.json();
}

export async function fetchReport(reportId: string) {
  const res = await fetch(`/report/${reportId}`);
  if (!res.ok) throw new Error('Report not found');
  return res.json();
}

export async function fetchSource(reportId: string, file: string): Promise<string> {
  const res = await fetch(`/source/${reportId}?file=${encodeURIComponent(file)}`);
  if (!res.ok) throw new Error('Source not available');
  const data = await res.json();
  return data.content as string;
}

export function useScanPoller(scanId: string | null, intervalMs = 1500) {
  const [state, setState] = useState<ScanState | null>(null);

  const refresh = useCallback(async () => {
    if (!scanId) return;
    try {
      const data = await fetchScan(scanId, false);
      setState(data);
    } catch {
      /* ignore */
    }
  }, [scanId]);

  useEffect(() => {
    refresh();
    if (!scanId) return;
    const id = setInterval(refresh, intervalMs);
    return () => clearInterval(id);
  }, [scanId, intervalMs, refresh]);

  return { state, refresh, setState };
}
