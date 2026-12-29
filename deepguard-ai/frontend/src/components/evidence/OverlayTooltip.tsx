import { Eye, ShieldAlert, Zap } from 'lucide-react';
import type { AnalysisOverlay } from '../../types/media';

interface OverlayTooltipProps {
  overlay: AnalysisOverlay;
}

export default function OverlayTooltip({ overlay }: OverlayTooltipProps) {
  return (
    <div className="absolute bottom-3 left-3 right-3 bg-gray-950/95 border border-sky-500/30 p-2.5 rounded-lg text-white text-xs font-sans shadow-lg flex items-start gap-2.5 z-20">
      <div className={`mt-0.5 p-1 rounded ${
        overlay.type === 'anomaly'
          ? 'bg-rose-500/20 text-rose-400'
          : overlay.type === 'light_vector'
          ? 'bg-teal-500/20 text-teal-400'
          : 'bg-sky-500/20 text-sky-450'
      }`}>
        {overlay.type === 'anomaly' ? (
          <ShieldAlert className="w-3.5 h-3.5" />
        ) : overlay.type === 'light_vector' ? (
          <Zap className="w-3.5 h-3.5" />
        ) : (
          <Eye className="w-3.5 h-3.5" />
        )}
      </div>
      <div>
        <div className="font-semibold tracking-wide text-gray-200">
          {overlay.label}
        </div>
        <div className="text-gray-400 text-[11px] mt-0.5 leading-relaxed">
          {overlay.description}
        </div>
      </div>
    </div>
  );
}
