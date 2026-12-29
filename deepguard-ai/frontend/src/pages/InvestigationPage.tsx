import AlertMessage from '../components/common/AlertMessage';
import PageTransition from '../components/layout/PageTransition';
import InvestigationReport from '../features/investigation/InvestigationReport';
import ScanProgress from '../features/investigation/ScanProgress';
import type { Investigation } from '../features/investigation/useInvestigation';
import UploadZone from '../features/upload/UploadZone';

interface InvestigationPageProps {
  investigation: Investigation;
}

export default function InvestigationPage({ investigation }: InvestigationPageProps) {
  const { report, isScanning, scanProgress, error, analyze, replayScan } = investigation;

  return (
    <PageTransition className="w-full bg-gray-950">
      <div className="py-24 md:py-32">
        <div className="max-w-[1200px] mx-auto px-5 space-y-12">
          <div className="text-center space-y-2 max-w-xl mx-auto">
            <span className="text-[10px] font-mono font-bold uppercase text-cyan-400 tracking-wider">AUTOMATED MEDIA ANALYSIS</span>
            <h2 className="text-3xl md:text-4xl font-black text-white tracking-tight">
              Media Analysis Workbench
            </h2>
            <p className="text-xs md:text-sm text-gray-450 leading-relaxed">
              Upload an image or video file to analyse it for signs of manipulation. URL analysis is not currently supported.
            </p>
          </div>

          {/* Main centered structured drag & drop zone */}
          <div className="max-w-2xl mx-auto space-y-8">

            {/* Concentrated Upload Zone */}
            <div className="shadow-2xl">
              <UploadZone onFileSelect={analyze} isLoading={isScanning} />
            </div>

            {/* Progression Bar */}
            {isScanning && <ScanProgress progress={scanProgress} />}
            {error && <AlertMessage message={error} />}
          </div>

          {!isScanning && report && <InvestigationReport report={report} onReScan={replayScan} />}
        </div>
      </div>
    </PageTransition>
  );
}
