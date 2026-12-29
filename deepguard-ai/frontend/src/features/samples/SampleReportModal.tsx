import { motion } from 'motion/react';
import { createPortal } from 'react-dom';
import { Download, X } from 'lucide-react';
import AlertMessage from '../../components/common/AlertMessage';
import InteractiveViewer from '../../components/evidence/InteractiveViewer';
import type { MediaReport } from '../../types/media';
import { confidencePercent, VERDICT_STYLES } from '../../utils/verdictStyles';
import { usePdfExport } from '../reports/usePdfExport';

interface SampleReportModalProps {
  sample: MediaReport;
  onClose: () => void;
}

export default function SampleReportModal({ sample, onClose }: SampleReportModalProps) {
  const { isExporting, exportError, exportPdf } = usePdfExport();
  const style = VERDICT_STYLES[sample.class];

  // Rendered in <body>: inside <main> the header and footer would cover it.
  return createPortal(
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="fixed inset-0 bg-black/90 backdrop-blur-md z-50 flex items-center justify-center p-4 overflow-y-auto"
    >
      <motion.div
        initial={{ scale: 0.95, y: 15 }}
        animate={{ scale: 1, y: 0 }}
        exit={{ scale: 0.95, y: 15 }}
        className="bg-gray-950 border border-gray-900 rounded-3xl max-w-4xl w-full p-6 md:p-8 space-y-6 relative max-h-[90vh] overflow-y-auto shadow-2xl"
      >
        <button
          onClick={onClose}
          className="absolute top-5 right-5 p-2 bg-gray-900 text-gray-400 hover:text-white rounded-full transition-all duration-300"
          title="Close Modal"
        >
          <X className="w-5 h-5" />
        </button>

        <div className="border-b border-gray-900 pb-4">
          <span className="text-[10px] bg-cyan-950/60 text-cyan-400 px-3 py-1 border border-cyan-900/40 rounded font-mono font-bold tracking-widest uppercase">
            ILLUSTRATIVE EXAMPLE, NOT A GENUINE DETECTION
          </span>
          <h2 className="text-xl md:text-2xl font-black text-white mt-3">
            {sample.title}
          </h2>
          <p className="text-xs text-gray-450 mt-1">Invented findings for category: {sample.category}</p>
        </div>

        {/* Diagnostic Split Layout */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">

          {/* Interactive Viewer visual highlight */}
          <div className="lg:col-span-6 space-y-4">
            <InteractiveViewer media={sample} />
          </div>

          {/* Analysis report telemetry outcomes */}
          <div className="lg:col-span-6 space-y-5">
            <div className="grid grid-cols-2 gap-4">
              <div className="p-4 bg-gray-900/50 rounded-xl border border-gray-900">
                <span className="text-[9px] font-mono text-gray-500 uppercase block tracking-wider">Example Result</span>
                <div className={`text-sm font-black mt-1 uppercase ${style.shortLabelClass}`}>
                  {style.shortLabel}
                </div>
              </div>
              <div className="p-4 bg-gray-900/50 rounded-xl border border-gray-900">
                <span className="text-[9px] font-mono text-gray-500 uppercase block tracking-wider">Example Score</span>
                <div className="text-sm font-black mt-1 text-cyan-400">
                  {confidencePercent(sample)}% (invented)
                </div>
              </div>
            </div>

            <div className="p-5 bg-gray-900/50 rounded-2xl border border-gray-900 space-y-3">
              <span className="text-[10px] font-mono text-gray-400 uppercase tracking-wider block">Example Findings:</span>
              <ul className="space-y-2.5 text-xs text-gray-300 leading-relaxed">
                {sample.findings.map((f, i) => (
                  <li key={i} className="flex items-start gap-2.5">
                    <span className={`w-1.5 h-1.5 rounded-full mt-1.5 ${style.fillClass}`} />
                    <span>{f}</span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="p-5 bg-cyan-950/20 border border-cyan-900/55 rounded-xl text-xs text-gray-300 leading-relaxed">
              <strong className="text-cyan-400 block mb-1">Example Summary:</strong>
              {sample.explanation}
            </div>

            <div className="flex gap-2 justify-end pt-2">
              <button
                onClick={() => exportPdf(sample)}
                disabled={isExporting}
                className="px-5 py-2.5 bg-gray-900 hover:bg-gray-800 border border-gray-800 hover:border-cyan-500 text-xs font-bold text-white rounded-xl transition flex items-center gap-2"
              >
                <Download className="w-3.5 h-3.5" />
                <span>{isExporting ? 'Compiling Document...' : 'Download Example'}</span>
              </button>
              <button
                onClick={onClose}
                className="px-5 py-2.5 bg-cyan-950 hover:bg-cyan-900 border border-cyan-900 text-xs font-bold text-cyan-400 rounded-xl transition"
              >
                Close Example
              </button>
            </div>
            {exportError && <AlertMessage message={exportError} />}
          </div>

        </div>
      </motion.div>
    </motion.div>,
    document.body,
  );
}
