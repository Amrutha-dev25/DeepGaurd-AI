import { motion } from 'motion/react';
import { ArrowRight, Sparkles } from 'lucide-react';
import FadeInSection from '../../components/common/FadeInSection';
import type { TabId } from '../../types/navigation';

interface HeroSectionProps {
  onNavigate: (tab: TabId) => void;
}

export default function HeroSection({ onNavigate }: HeroSectionProps) {
  return (
    <FadeInSection className="relative bg-gray-950 py-24 md:py-32 border-b border-gray-900/60 overflow-hidden">
      <div className="max-w-[1200px] mx-auto px-5 text-center relative z-10 space-y-6">
        {/* Cyber decorative badge */}
        <motion.span
          initial={{ scale: 0.95, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={{ delay: 0.2 }}
          className="inline-flex items-center gap-1.5 text-[10px] font-mono tracking-widest bg-cyan-950/80 text-cyan-400 border border-cyan-800/60 px-4 py-1.5 rounded-full uppercase shadow-[0_0_15px_rgba(34,211,238,0.15)]"
        >
          <Sparkles className="w-3.5 h-3.5 animate-pulse text-cyan-400" />
          DEEPFAKE ANALYSIS PROTOTYPE
        </motion.span>

        <h1 className="text-4xl md:text-6xl lg:text-7xl font-black text-transparent bg-clip-text bg-gradient-to-r from-white via-cyan-100 to-sky-300 tracking-tight leading-none mx-auto max-w-4xl py-2">
          Deepfake Forensics Intelligence Lab
        </h1>

        <p className="text-sm md:text-base text-gray-400 max-w-2xl mx-auto tracking-wide leading-relaxed">
          Upload an image or video to check it for signs of manipulation.
          The result is an automated assessment, not proof of authenticity.
        </p>

        <div className="pt-6 flex flex-col sm:flex-row items-center justify-center gap-4">
          <button
            onClick={() => onNavigate('test')}
            className="w-full sm:w-auto flex items-center justify-center gap-2 px-8 py-4 bg-gradient-to-r from-cyan-600 to-sky-700 hover:from-cyan-500 hover:to-sky-600 text-white rounded-xl text-xs font-bold tracking-wider uppercase transition-all duration-300 shadow-[0_4px_15px_rgba(6,182,212,0.25)] hover:scale-[1.03] active:scale-95 group"
            id="hero-start-testing-btn"
          >
            <span>Start Testing Workbench</span>
            <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition-transform" />
          </button>
          <button
            onClick={() => onNavigate('samples')}
            className="w-full sm:w-auto px-8 py-4 bg-gray-900/65 hover:bg-gray-900 border border-gray-800 hover:border-cyan-500/40 text-gray-200 rounded-xl text-xs font-bold tracking-wider uppercase transition-all duration-300 hover:scale-[1.03] active:scale-95"
            id="hero-view-samples-btn"
          >
            View Sample Cases
          </button>
        </div>
      </div>
    </FadeInSection>
  );
}
