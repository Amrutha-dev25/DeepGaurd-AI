import { Shield } from 'lucide-react';
import FadeInSection from '../../components/common/FadeInSection';

export default function NoticeSection() {
  return (
    <FadeInSection className="bg-gray-950 py-20 border-b border-gray-900/60">
      <div className="max-w-[1200px] mx-auto px-5">
        <div className="p-6 md:p-8 rounded-2xl bg-gradient-to-r from-red-950/20 to-rose-950/5 border border-red-900/25 text-red-300 text-sm flex flex-col sm:flex-row items-center sm:items-start gap-4 max-w-4xl mx-auto shadow-inner">
          <div className="p-3 bg-red-950/60 rounded-xl border border-red-800/30 text-rose-450 flex-shrink-0 animate-pulse">
            <Shield className="w-5.5 h-5.5" />
          </div>
          <div className="space-y-1.5 text-center sm:text-left">
            <span className="font-extrabold text-white text-xs uppercase tracking-widest flex items-center justify-center sm:justify-start gap-1.5 select-none">
              Prototype Notice
            </span>
            <p className="text-gray-400 text-xs leading-relaxed">
              This is a research prototype. It measures error levels, noise, compression and frequency patterns, and relies on configured AI services to assess manipulation. Results are automated and can be wrong. View the illustrative example reports on the samples tab, or upload an image or video.
            </p>
          </div>
        </div>
      </div>
    </FadeInSection>
  );
}
