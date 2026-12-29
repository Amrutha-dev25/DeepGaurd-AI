import { motion } from 'motion/react';
import { Download } from 'lucide-react';
import AlertMessage from '../../components/common/AlertMessage';
import InteractiveViewer from '../../components/evidence/InteractiveViewer';
import type { MediaReport } from '../../types/media';
import { ASSESSMENT_NOTE, confidencePercent, RISK_BADGE_CLASS, VERDICT_STYLES } from '../../utils/verdictStyles';
import { usePdfExport } from '../reports/usePdfExport';

interface InvestigationReportProps {
  report: MediaReport;
  onReScan: () => void;
}

export default function InvestigationReport({ report, onReScan }: InvestigationReportProps) {
  const { isExporting, exportError, exportPdf } = usePdfExport();
  const style = VERDICT_STYLES[report.class];

  return (
    <motion.div
      initial={{ opacity: 0, y: 30 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true }}
      transition={{ duration: 0.6 }}
      className="border-t border-gray-900 pt-20 space-y-12 max-w-4xl mx-auto"
      id="test-report-panel-container"
    >
      <div className="text-center space-y-2">
        <span className="text-[10px] font-mono tracking-widest text-emerald-400 bg-emerald-950/60 px-4 py-1 rounded border border-emerald-900/50 uppercase font-extrabold">
          REPORT GENERATED
        </span>
        <h3 className="text-2xl md:text-3xl font-black text-white tracking-tight">
          Analysis Results
        </h3>
        <p className="text-xs text-gray-450 leading-relaxed">
          Measurements and assessment for the file you uploaded.
        </p>
      </div>

      {/* Main diagnostic workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
        {/* Visualizer output */}
        <div className="lg:col-span-6 space-y-4">
          <InteractiveViewer
            key={`viewer-${report.id}`}
            media={report}
            onReScan={onReScan}
          />
        </div>

        {/* Numerical and Descriptive Disclosures */}
        <div className="lg:col-span-6 space-y-6">

          {/* Prediction Badge, Confidence, and Threat Level */}
          <div className="space-y-4">
            <div className="p-5 bg-gray-950 rounded-2xl border border-gray-900 flex items-center justify-between shadow-sm">
              <div>
                <span className="text-[9px] text-gray-500 font-mono block uppercase tracking-wider">AUTOMATED ASSESSMENT</span>
                <div className={`text-lg font-black mt-1 uppercase tracking-tight ${style.reportLabelClass}`}>
                  {style.reportLabel}
                </div>
                <p className="text-xs text-gray-300 mt-2 pr-4 leading-relaxed" id="assessment-note">{ASSESSMENT_NOTE}</p>
              </div>
              <div className={`px-3 py-1.5 text-[10px] font-bold rounded uppercase border font-mono tracking-wider ${RISK_BADGE_CLASS[report.risk]}`}>
                {report.risk} Risk Threat
              </div>
            </div>

            {/* Precision Meter */}
            <div className="p-5 bg-gray-950 border border-gray-900 rounded-2xl space-y-3.5 shadow-sm">
              <div className="flex justify-between items-center text-xs text-gray-400">
                <span>Confidence score (not a measured accuracy):</span>
                <strong className="text-cyan-400 font-mono font-black">{confidencePercent(report)}%</strong>
              </div>
              <div className="w-full bg-gray-900 h-2 rounded-full overflow-hidden">
                <div
                  className={`h-full rounded-full ${style.fillClass}`}
                  style={{ width: `${confidencePercent(report)}%` }}
                />
              </div>
            </div>
          </div>

          {/* Explanation in clear, simple English */}
          <div className="p-6 bg-cyan-950/20 border border-cyan-900/50 rounded-2xl space-y-2 shadow-inner">
            <h4 className="text-xs font-bold text-cyan-300 uppercase tracking-wider font-mono">Analysis Summary (Simple English)</h4>
            <p className="text-xs text-gray-300 leading-relaxed">
              {report.explanation}
            </p>
          </div>

          {/* Diagnostic Signatures List */}
          <div className="p-6 bg-gray-950 border border-gray-900 rounded-2xl shadow-sm">
            <span className="text-[10px] text-gray-500 font-mono block mb-3.5 uppercase tracking-wider">Target Findings:</span>
            <ul className="space-y-3.5">
              {report.findings.map((f, i) => (
                <li key={i} className="flex items-start gap-3 text-xs text-gray-300 leading-relaxed">
                  <span className={`w-1.5 h-1.5 rounded-full mt-1.5 ${style.fillClass}`} />
                  <span>{f}</span>
                </li>
              ))}
            </ul>
          </div>

          {/* Actions pane: PDF download */}
          <div className="pt-4 border-t border-gray-900/60 flex justify-end">
            <button
              onClick={() => exportPdf(report)}
              disabled={isExporting}
              className="px-6 py-3.5 bg-gradient-to-r from-cyan-600 to-sky-700 hover:from-cyan-500 hover:to-sky-600 text-white rounded-xl text-xs font-black tracking-wider uppercase transition-all duration-200 flex items-center gap-2 hover:shadow-[0_4px_15px_rgba(6,182,212,0.15)]"
              id="export-pdf-report-trigger-btn"
            >
              <Download className="w-3.5 h-3.5" />
              <span>{isExporting ? 'Compiling File...' : 'Download Report as PDF'}</span>
            </button>
          </div>
          {exportError && <AlertMessage message={exportError} />}

        </div>
      </div>
    </motion.div>
  );
}
