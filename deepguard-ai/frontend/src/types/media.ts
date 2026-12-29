import type { DiagnosticImages } from './api';

export interface AnalysisOverlay {
  id: string;
  type: 'landmark' | 'anomaly' | 'light_vector';
  x: number;
  y: number;
  w?: number;
  h?: number;
  label: string;
  description?: string;
}

/** One analysed file, as shown in the UI. Built from a backend response or a sample. */
export interface MediaReport {
  id: string;
  title: string;
  /** Hand-written demonstration content, not the result of an analysis. */
  isExample?: boolean;
  type: 'image' | 'video';
  class: 'Real' | 'Fake' | 'Inconclusive';
  confidence: number;
  risk: 'Low' | 'Medium' | 'High';
  findings: string[];
  explanation: string;
  checkCirculating: string;
  url: string;
  /** SHA-256 of the uploaded file, computed by the backend. */
  sha256?: string;
  category: string;
  overlays: AnalysisOverlay[];
  diagnosticImages?: DiagnosticImages;
}
