import type { BackendAnalysisResponse } from '../types/api';
import type { MediaReport } from '../types/media';
import { toMediaReport } from './analysisMapper';
import { postForm } from './apiClient';

export async function analyzeMedia(file: File, externalServices: readonly string[]): Promise<MediaReport> {
  const form = new FormData();
  form.append('file', file);
  // The backend sends nothing to any service that is not named here.
  form.append('external_services', externalServices.join(','));
  const data = await postForm<BackendAnalysisResponse>('/api/analyze', form);
  return toMediaReport(data, file, URL.createObjectURL(file));
}
