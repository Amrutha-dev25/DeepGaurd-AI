import type { MediaReport } from '../types/media';

interface VerdictDisplay {
  suspectClass: MediaReport['class'];
  risk: MediaReport['risk'];
  category: string;
  recognised: boolean;
}

const DISPLAY: Record<string, VerdictDisplay> = {
  real: { suspectClass: 'Real', risk: 'Low', category: 'No Manipulation Detected', recognised: true },
  fake: { suspectClass: 'Fake', risk: 'High', category: 'Suspected Manipulation', recognised: true },
  inconclusive: { suspectClass: 'Inconclusive', risk: 'Medium', category: 'Inconclusive Result', recognised: true },
  error: { suspectClass: 'Inconclusive', risk: 'Medium', category: 'Analysis Error', recognised: true },
};

/** Only an explicit "real" is shown as Real. Anything unrecognised is Inconclusive. */
export function classifyVerdict(verdict: unknown): VerdictDisplay {
  const key = typeof verdict === 'string' ? verdict.trim().toLowerCase() : '';
  return Object.hasOwn(DISPLAY, key)
    ? DISPLAY[key]
    : { suspectClass: 'Inconclusive', risk: 'Medium', category: 'Unrecognised Result', recognised: false };
}

/** A confidence from 0 to 1, or 0 when the value is missing or invalid. */
export function safeConfidence(value: unknown): number {
  return typeof value === 'number' && value >= 0 && value <= 1 ? value : 0;
}
