/** The JSON returned by POST /api/analyze. Must match backend/app/api/responses.py. */

export interface DiagnosticImages {
  ela?: string;
  fft?: string;
  dct?: string;
  wavelet_hh?: string;
  edges_canny?: string;
  edges_sobel?: string;
  edges_laplacian?: string;
}

export interface AnomalyRegion {
  x: number;
  y: number;
  w?: number;
  h?: number;
  label?: string;
  source?: string;
  intensity?: number;
}

export interface FrameAnalysisEntry {
  frame_index: number;
  verdict: string;
  confidence: number;
  raw_prob: number | null;
  summary: string;
}

export interface BackendAnalysisResponse {
  verdict: string;
  confidence: number;
  confidence_percent: number;
  analysis_summary: string;
  forensic_observations: string[];
  visual_observations: string[];
  supporting_evidence: string[];
  conflicting_evidence: string[];
  limitations: string;
  recommendations: string[];
  explanation: string;
  key_indicators: string[];
  frame_analysis?: FrameAnalysisEntry[] | null;
  raw_prob?: number | null;
  ela: { summary: string; diff_bbox?: unknown; mean_difference?: number };
  exif: { summary: string; exif: Record<string, unknown>; editing_software: string[]; ai_generation_tools: string[] };
  hash: { sha256: string; phash: string };
  noise: { noise_variance?: number; evidence: string };
  compression: { estimated_quality?: number; evidence: string };
  fft: { high_freq_ratio?: number; evidence: string };
  temporal: { frame_count: number; motion_score?: number; evidence: string };
  diagnostic_images: DiagnosticImages;
  anomaly_regions: AnomalyRegion[];
  pipeline: {
    routing: Record<string, unknown>;
    model_used: string;
    pipeline_time_seconds: number;
    fallback_triggered: boolean;
    degraded: boolean;
    mode: string;
    detection_available: boolean;
  };
  agent_logs: unknown[];
  request_id: string;
  report_text?: string;
  report_markdown?: string;
}
