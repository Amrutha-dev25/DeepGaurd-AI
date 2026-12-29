import { useState } from 'react';
import type { MediaReport } from '../../types/media';
import { exportReportPdf } from './exportReportPdf';

// Long enough for the button to show that something is happening.
const EXPORT_DELAY_MS = 1200;

export function usePdfExport() {
  const [isExporting, setIsExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  const exportPdf = (report: MediaReport) => {
    setIsExporting(true);
    setExportError(null);
    setTimeout(() => {
      try {
        exportReportPdf(report);
      } catch (err) {
        console.error('PDF export failed:', err);
        setExportError('The PDF could not be created. Please try again.');
      } finally {
        setIsExporting(false);
      }
    }, EXPORT_DELAY_MS);
  };

  return { isExporting, exportError, exportPdf };
}
