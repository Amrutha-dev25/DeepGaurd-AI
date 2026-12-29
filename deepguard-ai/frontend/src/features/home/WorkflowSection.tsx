import { motion } from 'motion/react';
import FadeInSection from '../../components/common/FadeInSection';

const WORKFLOW_STEPS = [
  { step: "01", title: "Upload Media", desc: "Drag & drop an image or video file. URL analysis is not currently supported." },
  { step: "02", title: "Analyze Features", desc: "Measure error levels (ELA), noise, compression and frequency patterns, and read image metadata." },
  { step: "03", title: "Assess Manipulation", desc: "Configured AI services assess the file. If none is available, the result is inconclusive." },
  { step: "04", title: "Generate Report", desc: "See the result, confidence score and findings, and download them as a PDF." },
];

export default function WorkflowSection() {
  return (
    <FadeInSection className="bg-gray-900/10 py-24 md:py-32">
      <div className="max-w-[1200px] mx-auto px-5 space-y-12">
        <div className="text-center max-w-xl mx-auto space-y-2">
          <span className="text-[10px] font-mono font-bold uppercase text-cyan-400 tracking-wider">DIAGNOSTIC WORKFLOW</span>
          <h2 className="text-2xl md:text-3xl font-black text-white tracking-tight">How the Forensic Module Operates</h2>
          <p className="text-xs text-gray-455 leading-relaxed">
            Every upload goes through these four steps.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-6 md:gap-8">
          {WORKFLOW_STEPS.map((wf, idx) => (
            <motion.div
              key={idx}
              initial={{ opacity: 0, y: 15 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ delay: idx * 0.1, duration: 0.5 }}
              className="bg-gray-950/80 border border-gray-900 p-6 rounded-2xl relative group hover:scale-[1.03] hover:border-cyan-500/20 hover:shadow-[0_4px_25px_rgba(6,182,212,0.05)] transition-all duration-300 flex flex-col justify-between h-48"
            >
              <div>
                <div className="text-3xl font-black text-gray-800 font-mono tracking-tight group-hover:text-cyan-500/20 transition-colors duration-300">{wf.step}</div>
                <h4 className="text-sm font-bold text-gray-200 mt-2">{wf.title}</h4>
              </div>
              <p className="text-xs text-gray-450 leading-relaxed">{wf.desc}</p>
            </motion.div>
          ))}
        </div>
      </div>
    </FadeInSection>
  );
}
