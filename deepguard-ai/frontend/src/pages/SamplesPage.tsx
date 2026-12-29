import { useState } from 'react';
import { AnimatePresence } from 'motion/react';
import PageTransition from '../components/layout/PageTransition';
import SampleCard from '../features/samples/SampleCard';
import SampleReportModal from '../features/samples/SampleReportModal';
import { STATIC_SAMPLES } from '../features/samples/samples';
import type { MediaReport } from '../types/media';

export default function SamplesPage() {
  const [openSample, setOpenSample] = useState<MediaReport | null>(null);

  return (
    <PageTransition className="w-full bg-gray-950">
      <div className="py-24 md:py-32">
        <div className="max-w-[1200px] mx-auto px-5 space-y-12">
          <div className="text-center space-y-2 max-w-2xl mx-auto">
            <span className="text-[10px] font-mono font-bold uppercase text-cyan-400 tracking-wider">ILLUSTRATIVE EXAMPLES</span>
            <h2 className="text-3xl md:text-4xl font-black text-white tracking-tight">
              Example Forensic Reports
            </h2>
            <p className="text-xs md:text-sm text-gray-450 leading-relaxed">
              These reports were written by hand to show what a report looks like. The findings and scores are invented, and none of them is a genuine detection.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-8" id="certified-samples-grid">
            {STATIC_SAMPLES.map((sample) => (
              <SampleCard key={sample.id} sample={sample} onOpen={setOpenSample} />
            ))}
          </div>
        </div>
      </div>

      <AnimatePresence>
        {openSample && (
          <SampleReportModal key={openSample.id} sample={openSample} onClose={() => setOpenSample(null)} />
        )}
      </AnimatePresence>
    </PageTransition>
  );
}
