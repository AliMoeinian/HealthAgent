import axios from 'axios';

export const API_BASE_URL =
  process.env.REACT_APP_API_URL || 'http://localhost:5000/api';

export const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000,
});

api.interceptors.request.use((config) => {
  const raw = localStorage.getItem('user');
  if (raw) {
    try {
      const parsed = JSON.parse(raw);
      if (parsed?.token) {
        config.headers = config.headers || {};
        config.headers.Authorization = `Bearer ${parsed.token}`;
      }
    } catch {
      // ignore corrupted storage
    }
  }
  return config;
});

// --- Shared Types ---

export interface AuthUser {
  user_id: number;
  first_name: string;
  last_name?: string;
  has_profile: boolean;
  token: string;
}

export type AgentType =
  | 'HealthSummary'
  | 'FitnessTrainer'
  | 'Nutritionist'
  | 'HealthAdvisor';

export interface Citation {
  rank?: number;
  chunk_id?: number;
  title: string;
  source_type: string;
  source_id?: string;
  section?: string;
  record_date?: string;
  week_label?: string;
  snippet?: string;
  scores?: {
    vector: number;
    bm25: number;
    rrf: number;
    final: number;
  };
}

export interface PlanInfo {
  has_plan: boolean;
  content: string;
  is_updated: boolean;
  modifications?: string | null;
  version?: number;
  last_updated?: string | null;
  sources?: Citation[];
  conversation_count?: number;
  enhanced_memory?: boolean;
  rag_enabled?: boolean;
  error?: string | null;
}

export type PlansMap = Record<AgentType, PlanInfo>;

export interface HealthDocumentSummary {
  id: number;
  doc_type: 'inbody' | 'medical_lab' | 'clinical_note' | 'other';
  original_filename: string;
  mime_type: string;
  file_size: number;
  report_date: string;
  week_label?: string;
  user_notes?: string;
  extraction_status: string;
  extraction_method: string;
  extracted_summary?: string;
  warnings: string[];
  chunk_count: number;
  metrics_count: number;
  labs_count: number;
  body_metrics?: Record<string, number | null>;
  created_at: string;
}

export interface HealthDocumentDetail extends HealthDocumentSummary {
  raw_text?: string;
  extracted_data: {
    report_type?: string;
    report_date?: string;
    summary?: string;
    body_metrics?: Record<string, number | null>;
    lab_results?: LabMarkerInput[];
    clinical_notes?: string[];
    segmental_analysis?: Record<string, any>;
    extra_metrics?: Record<string, any>;
  };
}

export interface LabMarkerInput {
  marker_name: string;
  value_numeric?: number | null;
  value_text?: string;
  unit?: string | null;
  reference_range?: string | null;
  status?: string;
  category?: string;
  notes?: string | null;
}

export interface MetricDelta {
  key: string;
  label: string;
  unit: string;
  latest: number;
  latest_date: string;
  previous: number | null;
  previous_date: string | null;
  baseline: number | null;
  baseline_date: string | null;
  delta_previous: number | null;
  delta_baseline: number | null;
  weekly_rate: number | null;
  lower_better: boolean;
}

export interface LabTrend {
  marker_key: string;
  marker_name: string;
  category: string;
  unit: string | null;
  reference_range: string | null;
  latest_value: number | string;
  latest_date: string;
  latest_status: string;
  previous_value: number | string | null;
  previous_date: string | null;
  delta: number | null;
  pct_change: number | null;
  history: Array<{ date: string; value: number | string; status: string }>;
}

export interface BodyMetricRecord {
  id: number;
  document_id: number | null;
  document_name?: string | null;
  source: string;
  recorded_date: string;
  week_label?: string | null;
  weight_kg?: number | null;
  height_cm?: number | null;
  bmi?: number | null;
  body_fat_pct?: number | null;
  skeletal_muscle_kg?: number | null;
  lean_body_mass_kg?: number | null;
  visceral_fat_level?: number | null;
  bmr_kcal?: number | null;
  total_body_water_l?: number | null;
  inbody_score?: number | null;
  resting_hr_bpm?: number | null;
  vo2_max?: number | null;
  notes?: string | null;
}

export interface LongitudinalSummary {
  check_in_count: number;
  latest_date: string | null;
  baseline_date: string | null;
  latest_metrics: BodyMetricRecord | null;
  body_metrics_history: BodyMetricRecord[];
  metric_deltas: MetricDelta[];
  lab_trends: LabTrend[];
  flagged_labs: LabTrend[];
  insights: string[];
  discrepancies: Array<{
    field: string;
    form_value: string;
    report_value: string;
    report_date: string;
    note: string;
  }>;
  energy_targets: {
    bmr: number | null;
    tdee: number | null;
    caloric_target: number;
    protein_g?: number;
    carbs_g?: number;
    fat_g?: number;
    method: string;
    goal_note?: string;
  };
  marathon_insights: {
    is_endurance_focused: boolean;
    target_race_date?: string | null;
    target_distance?: string | null;
    signals: string[];
  };
}

export interface RagChunkResult {
  chunk_id: number;
  title: string;
  source_type: string;
  section: string;
  record_date?: string;
  week_label?: string;
  content: string;
  scores: {
    vector: number;
    bm25: number;
    rrf: number;
    final: number;
  };
}

export interface RagSearchResponse {
  query: string;
  expanded_terms: string[];
  temporal_intent: string;
  embedding_provider?: string;
  embedding_model?: string;
  chunks: RagChunkResult[];
  citations: Citation[];
  total_indexed: number;
}

export interface RagStatus {
  total_chunks: number;
  by_source_type: Record<string, { count: number; latest_date: string | null }>;
  document_count: number;
  active_memories: number;
  embedding_provider: string;
  embedding_model: string;
  bm25_engine: string;
  hybrid_fusion: string;
}

export interface MemoryFact {
  id: number;
  agent_type: string;
  memory_type: string;
  content: string;
  importance: number;
  created_at: string;
  updated_at: string;
}
