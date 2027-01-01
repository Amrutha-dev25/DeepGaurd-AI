import { useCallback, useEffect, useRef, useState } from 'react';
import { analyzeMedia } from '../../services/analysisService';
import { ApiError } from '../../services/apiClient';
import type { MediaReport } from '../../types/media';

/**
 * One investigation: idle, scanning, then a report or an error.
 *
 * Progress is an animation. The backend does not report real progress, so the
 * bar waits at 90% until the answer arrives.
 */
export function useInvestigation() {
  const [report, setReport] = useState<MediaReport | null>(null);
  const [isScanning, setIsScanning] = useState(false);
  const [scanProgress, setScanProgress] = useState(100);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | undefined>(undefined);

  const animate = useCallback((step: number, everyMs: number, limit: number, onDone?: () => void) => {
    clearInterval(timer.current);
    let progress = 0;
    setScanProgress(0);
    timer.current = setInterval(() => {
      progress = Math.min(progress + step, limit);
      setScanProgress(progress);
      if (progress === limit) {
        clearInterval(timer.current);
        onDone?.();
      }
    }, everyMs);
  }, []);

  useEffect(() => () => clearInterval(timer.current), []);

  /** Plays the scan animation, then shows the current report. No new request is made. */
  const replayScan = useCallback(() => {
    setIsScanning(true);
    animate(2, 25, 100, () => setIsScanning(false));
  }, [animate]);

  const analyze = async (file: File, externalServices: readonly string[]) => {
    if (isScanning) return;
    if (report) URL.revokeObjectURL(report.url);
    setReport(null);
    setError(null);
    setIsScanning(true);
    animate(3, 200, 90);
    try {
      setReport(await analyzeMedia(file, externalServices));
      replayScan();
    } catch (err) {
      console.error('Analysis failed:', err);
      clearInterval(timer.current);
      setError(err instanceof ApiError ? err.message : 'The analysis result could not be processed.');
      setIsScanning(false);
    }
  };

  return { report, isScanning, scanProgress, error, analyze, replayScan };
}

export type Investigation = ReturnType<typeof useInvestigation>;
