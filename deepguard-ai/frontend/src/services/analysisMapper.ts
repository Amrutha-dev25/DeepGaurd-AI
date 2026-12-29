import type { BackendAnalysisResponse } from '../types/api';
import type { AnalysisOverlay, MediaReport } from '../types/media';
import { classifyVerdict, safeConfidence } from '../utils/verdict';

/** Turn a backend response into the report the UI shows. `url` is the local preview. */
export function toMediaReport(data: BackendAnalysisResponse, file: File, url: string): MediaReport {
  const { suspectClass, risk, category, recognised } = classifyVerdict(data.verdict);

  const findings: string[] = [];

  if (Array.isArray(data.forensic_observations) && data.forensic_observations.length > 0) {
    data.forensic_observations.forEach((obs) => findings.push(obs));
  }
  if (Array.isArray(data.visual_observations) && data.visual_observations.length > 0) {
    data.visual_observations.forEach((obs) => findings.push(`[Visual] ${obs}`));
  }
  if (Array.isArray(data.supporting_evidence) && data.supporting_evidence.length > 0) {
    data.supporting_evidence.forEach((ev) => findings.push(`[Supporting] ${ev}`));
  }
  if (Array.isArray(data.conflicting_evidence) && data.conflicting_evidence.length > 0) {
    data.conflicting_evidence.forEach((ev) => findings.push(`[Conflict] ${ev}`));
  }
  if (data.limitations) {
    findings.push(`[Limitation] ${data.limitations}`);
  }

  if (findings.length === 0 && Array.isArray(data.key_indicators)) {
    data.key_indicators.forEach((k) => findings.push(k));
  }

  if (findings.length === 0) {
    if (data.ela?.summary) findings.push(`ELA: ${data.ela.summary}`);
    if (data.exif?.summary) findings.push(`EXIF: ${data.exif.summary}`);
    if (data.hash?.sha256) findings.push(`SHA-256: ${data.hash.sha256.slice(0, 32)}...`);
    if (data.noise?.evidence) findings.push(`Noise: ${data.noise.evidence}`);
    if (data.compression?.evidence) findings.push(`Compression: ${data.compression.evidence}`);
    if (data.fft?.evidence) findings.push(`FFT: ${data.fft.evidence}`);
  }

  const overlays: AnalysisOverlay[] = [];
  if (Array.isArray(data.anomaly_regions)) {
    data.anomaly_regions.forEach((region, idx) => {
      overlays.push({
        id: `anomaly-${idx}`,
        type: 'anomaly',
        x: region.x,
        y: region.y,
        w: region.w,
        h: region.h,
        label: region.label || 'Highlighted Area',
        description: region.source
          ? `Highest ${region.source} values in this image (average ${region.intensity || 'N/A'}). Nearly every image has such an area, so it is not evidence of manipulation.`
          : 'Area with the highest measured values. It is not evidence of manipulation.',
      });
    });
  }

  const hasConflicts = Array.isArray(data.conflicting_evidence) && data.conflicting_evidence.length > 0;
  const recommendations = hasConflicts
    ? `Conflicting evidence detected: ${data.conflicting_evidence.join('; ')}. ${(Array.isArray(data.recommendations) ? data.recommendations.join(' ') : 'Manual review recommended.')}`
    : (Array.isArray(data.recommendations)
      ? data.recommendations.join(' ')
      : 'No recommendations available.');

  return {
    id: `deepguard-${Date.now()}`,
    title: file.name,
    type: file.type.startsWith('video/') ? 'video' : 'image',
    class: suspectClass,
    confidence: recognised ? safeConfidence(data.confidence) : 0,
    risk,
    findings: findings.length > 0 ? findings : ['No forensic data available.'],
    explanation: data.analysis_summary || data.explanation || 'Forensic analysis completed.',
    checkCirculating: recommendations,
    url,
    sha256: data.hash?.sha256 || undefined,
    category,
    overlays,
    diagnosticImages: data.diagnostic_images,
  };
}
