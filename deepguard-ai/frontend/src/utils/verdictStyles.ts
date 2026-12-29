import type { MediaReport } from '../types/media';

interface VerdictStyle {
  /** Text for the sample card badge, the sample report, the full report and the PDF. */
  cardLabel: string;
  shortLabel: string;
  reportLabel: string;
  pdfLabel: string;
  cardBadgeClass: string;
  cardConfidenceClass: string;
  shortLabelClass: string;
  reportLabelClass: string;
  /** Bullets and the confidence bar. */
  fillClass: string;
  rgb: [number, number, number];
}

/** Shown next to every result, on screen and in the PDF. */
export const ASSESSMENT_NOTE = 'Automated assessment, not proof that the file is authentic or manipulated. Detection accuracy has not yet been independently validated.';

/** The only place that decides how each verdict looks. */
export const VERDICT_STYLES: Record<MediaReport['class'], VerdictStyle> = {
  Fake: {
    cardLabel: 'DEEPFAKE ANOMALIES',
    shortLabel: '🔴 DEEPFAKE',
    reportLabel: '🔴 DEEPFAKE DETECTED',
    pdfLabel: 'DEEPFAKE ANOMALIES DETECTED',
    cardBadgeClass: 'text-rose-400 border-rose-900/50',
    cardConfidenceClass: 'text-rose-450',
    shortLabelClass: 'text-rose-400',
    reportLabelClass: 'text-rose-455',
    fillClass: 'bg-rose-500',
    rgb: [244, 63, 94],
  },
  Inconclusive: {
    cardLabel: 'INCONCLUSIVE — REVIEW',
    shortLabel: '🟡 INCONCLUSIVE',
    reportLabel: '🟡 INCONCLUSIVE — MANUAL REVIEW',
    pdfLabel: 'INCONCLUSIVE / MANUAL REVIEW RECOMMENDED',
    cardBadgeClass: 'text-amber-400 border-amber-900/50',
    cardConfidenceClass: 'text-amber-450',
    shortLabelClass: 'text-amber-400',
    reportLabelClass: 'text-amber-455',
    fillClass: 'bg-amber-500',
    rgb: [245, 158, 11],
  },
  Real: {
    cardLabel: 'NO MANIPULATION DETECTED',
    shortLabel: '🟢 NO MANIPULATION DETECTED',
    reportLabel: '🟢 No manipulation detected by the configured checks',
    pdfLabel: 'NO MANIPULATION DETECTED BY THE CONFIGURED CHECKS',
    cardBadgeClass: 'text-emerald-400 border-emerald-900/50',
    cardConfidenceClass: 'text-emerald-450',
    shortLabelClass: 'text-emerald-400',
    reportLabelClass: 'text-emerald-455',
    fillClass: 'bg-emerald-500',
    rgb: [16, 185, 129],
  },
};

export const RISK_BADGE_CLASS: Record<MediaReport['risk'], string> = {
  High: 'bg-rose-950/35 text-rose-400 border-rose-900/50',
  Medium: 'bg-amber-950/35 text-amber-400 border-amber-900/50',
  Low: 'bg-emerald-950/35 text-emerald-400 border-emerald-900/50',
};

export function confidencePercent(report: MediaReport): number {
  return Math.round(report.confidence * 100);
}
