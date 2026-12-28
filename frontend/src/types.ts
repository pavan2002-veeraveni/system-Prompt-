export interface Project {
  id: string;
  name: string;
  created_at: string;
}

export interface PromptVersion {
  id: string;
  project_id: string;
  version_label: string;
  prompt_text: string;
  change_note?: string | null;
  content_hash: string;
  created_at: string;
}

export interface PromptFileMeta {
  version: string;
  filename: string;
  content_hash: string;
  byte_size: number;
}

export interface TestCaseItem {
  stable_key: string;
  kind: "adherence" | "override";
  category: string;
  input_text: string;
  check_type: string;
  check_config_json: Record<string, unknown>;
  enabled: boolean;
}

export interface TraceItem {
  attempt: number;
  duration_ms: number;
  outcome: string;
  error_class?: string | null;
  retry_decision: string;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
}

export interface CaseResultItem {
  case_key: string;
  category: string;
  status: string;
  validation_status: string;
  latency_ms: number;
  retry_count: number;
  assertion_details: Record<string, unknown>;
  safe_evidence_summary?: string | null;
  traces: TraceItem[];
}

export interface EvaluationRun {
  id: string;
  suite_snapshot_hash: string;
  kind: string;
  provider_name: string;
  model_name: string;
  status: string;
  threshold: number;
  gate_passed: boolean;
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  pass_rate: number;
  aggregate_latency_ms: number;
  metrics: Record<string, number>;
  failed_case_keys: string[];
  results: CaseResultItem[];
}

export interface CompareResponse {
  same_suite_snapshot: boolean;
  suite_snapshot_hash: string;
  provider: string;
  model: string;
  version_a: { id: string; label: string; run: EvaluationRun };
  version_b: { id: string; label: string; run: EvaluationRun };
  delta_pass_rate: number;
  delta_latency_ms: number;
}
