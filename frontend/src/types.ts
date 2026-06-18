export type ScanMode = 'url' | 'github';

export interface BoundingBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface FindingEvidence {
  finding_id?: string;
  page_url?: string;
  browser?: string;
  device?: string;
  viewport?: string;
  screenshot_path?: string;
  annotated_screenshot_path?: string;
  bounding_box?: BoundingBox;
  timestamp?: string;
  reproduction_steps?: string[];
  console_context?: Array<{ level: string; text: string; location?: string }>;
  network_context?: Array<{ url: string; method?: string; status?: number }>;
  selector?: string;
  [key: string]: unknown;
}

export interface Finding {
  id: string;
  type: string;
  severity: string;
  title: string;
  description: string;
  recommendation?: string;
  page_url?: string;
  viewport?: string;
  selector?: string;
  screenshot?: string;
  screenshot_path?: string;
  annotated_screenshot_path?: string;
  browser?: string;
  device?: string;
  reproduction_steps?: string[];
  console_context?: FindingEvidence['console_context'];
  network_context?: FindingEvidence['network_context'];
  timestamp?: string;
  evidence?: FindingEvidence;
  bounding_box?: BoundingBox;
  root_cause?: string;
  suggested_fix?: string;
  before_after_example?: string;
  likely_file?: string;
  likely_line?: number;
  likely_component?: string;
  attribution_confidence?: number;
  matched_on?: string[];
  affected_pages?: string[];
  affected_viewports?: string[];
  occurrences?: number;
  suppressed_duplicates?: number;
  ai_verdict?: string;
  ai_status?: string;
  ai_confidence?: number;
  ai_reason?: string;
  improved_fix?: string;
  qc_priority?: string;
  release_bucket?: string;
  impact_summary?: string;
  failure_recording?: Record<string, unknown>;
  source_snippet?: {
    file: string;
    start_line: number;
    end_line: number;
    code: string;
    highlight_line?: number;
  };
}

export interface ScanEvent {
  scan_id: string;
  event_type: string;
  timestamp: string;
  message: string;
  payload: Record<string, unknown>;
}

export interface ScanProgress {
  repository_analysis: string;
  exploration: string;
  accessibility: string;
  layout: string;
  responsive: string;
  network: string;
  interaction_testing: string;
  security: string;
  performance: string;
  reporting: string;
}

export interface AIReviewSummary {
  enabled?: boolean;
  provider?: string;
  model?: string;
  status?: string;
  findings_reviewed?: number;
  success_count?: number;
  real?: number;
  uncertain?: number;
  likely_false_positives?: number;
  error?: string;
}

export interface DeploymentDiscoverySummary {
  manifest_found?: boolean;
  selected_url?: string;
  method?: string;
  verification_status?: string;
  runtime_scan_enabled?: boolean;
  message?: string;
  candidates_checked?: Array<{
    url: string;
    method: string;
    verified: boolean;
    status: string;
    reason?: string;
  }>;
}

export interface ScanState {
  scan_id: string;
  report_id: string;
  mode: string;
  target: string;
  status: string;
  current_page?: string;
  current_viewport?: string;
  current_screenshot?: string;
  current_action?: string;
  findings: Finding[];
  progress: ScanProgress;
  events: ScanEvent[];
  error?: string;
  raw_observation_count?: number;
  suppressed_duplicate_count?: number;
  normalized_finding_count?: number;
  ai_review?: AIReviewSummary;
  deployment_discovery?: DeploymentDiscoverySummary;
  console_logs?: Array<{ level: string; text: string; location?: string; page_url?: string }>;
  journey_results?: Array<Record<string, unknown>>;
  lighthouse_results?: Array<Record<string, unknown>>;
  browser_matrix?: Array<Record<string, unknown>>;
  device_matrix?: Array<Record<string, unknown>>;
  accessibility_summary?: Record<string, unknown>;
  security_summary?: Record<string, unknown>;
  content_summary?: Record<string, unknown>;
  content_suggestions?: Array<Record<string, unknown>>;
  qc_sections?: Record<string, unknown>;
  visual_suggestions?: Array<Record<string, unknown>>;
  diagnostic_findings?: Array<Record<string, unknown>>;
  raw_observation_findings?: Array<Record<string, unknown>>;
  content_findings?: Array<Record<string, unknown>>;
}
