import { motion } from 'motion/react';
import FadeInSection from '../../components/common/FadeInSection';

// The counters are invented examples. Do not put an accuracy figure here until one has been measured.
const STATS = [
  { label: "Total Handled Scans", value: "12,482", detail: "Illustrative example", color: "text-cyan-400" },
  { label: "Deepfakes Detected", value: "3,847", detail: "Illustrative example", color: "text-rose-450" },
  { label: "Detection Accuracy", value: "Not validated", detail: "No independent test yet", color: "text-amber-400" },
  { label: "Pending cases", value: "2", detail: "Illustrative example", color: "text-indigo-400" },
];

export default function StatsSection() {
  return (
    <FadeInSection className="bg-gray-900/10 py-24 md:py-32 border-b border-gray-900/60">
      <div className="max-w-[1200px] mx-auto px-5 space-y-12">
        <div className="text-center space-y-2">
          <span className="text-[10px] font-mono font-bold uppercase text-cyan-400 tracking-wider">EXAMPLE FIGURES</span>
          <h3 className="text-2xl md:text-3xl font-black text-white">System Operations Performance</h3>
          <p className="text-xs text-gray-450 max-w-sm mx-auto">
            Example figures, not live data. Detection accuracy has not yet been independently validated.
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6 md:gap-8" id="home-stats-matrix">
          {STATS.map((stat, i) => (
            <motion.div
              key={i}
              variants={{
                hidden: { opacity: 0, y: 15 },
                show: { opacity: 1, y: 0 }
              }}
              initial="hidden"
              whileInView="show"
              viewport={{ once: true }}
              transition={{ delay: i * 0.1, duration: 0.5 }}
              className="bg-gray-950/80 border border-gray-900 p-6 rounded-2xl flex flex-col justify-between h-48 hover:scale-[1.03] hover:border-cyan-500/20 hover:shadow-[0_4px_25px_rgba(6,182,212,0.06)] transition-all duration-300"
            >
              <h4 className="text-[10px] font-bold text-gray-400 uppercase tracking-widest">{stat.label}</h4>
              <div className="my-auto">
                <span className={`text-3xl md:text-4xl font-extrabold ${stat.color} tracking-tight font-mono`}>{stat.value}</span>
              </div>
              <p className="text-[10px] text-gray-500 font-mono">{stat.detail}</p>
            </motion.div>
          ))}
        </div>
      </div>
    </FadeInSection>
  );
}
