import { ShieldAlert, Zap } from 'lucide-react';
import type { AnalysisOverlay } from '../../types/media';

interface OverlayMarkerProps {
  overlay: AnalysisOverlay;
  onHover: (overlay: AnalysisOverlay | null) => void;
}

export default function OverlayMarker({ overlay, onHover }: OverlayMarkerProps) {
  const isAnomaly = overlay.type === 'anomaly';
  const isLight = overlay.type === 'light_vector';

  return (
    <div
      className="absolute"
      style={{ left: `${overlay.x}%`, top: `${overlay.y}%` }}
      onMouseEnter={() => onHover(overlay)}
      onMouseLeave={() => onHover(null)}
    >
      {isAnomaly ? (
        <div
          className="relative border-2 border-dashed border-rose-500/80 bg-rose-500/10 rounded cursor-help animate-pulse group"
          style={{
            width: `${Math.max((overlay.w || 10) * 3, 20)}px`,
            height: `${Math.max((overlay.h || 8) * 3, 16)}px`,
            transform: 'translate(-50%, -50%)'
          }}
          id={`anomaly-box-${overlay.id}`}
        >
          <span className="absolute -top-5 left-0 bg-rose-600 text-[9px] text-white font-mono font-bold px-1 py-0.5 rounded flex items-center gap-1 shadow">
            <ShieldAlert className="w-2.5 h-2.5" />
            HIGHLIGHT
          </span>
        </div>
      ) : isLight ? (
        <div
          className="relative flex items-center justify-center cursor-help group"
          style={{ transform: 'translate(-50%, -50%)' }}
          id={`light-vector-${overlay.id}`}
        >
          <div className="w-8 h-8 rounded-full border border-teal-500 bg-teal-500/20 flex items-center justify-center animate-spin-slow">
            <Zap className="w-3.5 h-3.5 text-teal-400" />
          </div>
          <div className="absolute top-8 bg-teal-900 border border-teal-500 text-[9px] text-teal-350 font-mono px-1 py-0.5 rounded shadow whitespace-nowrap">
            LIGHT VECTOR
          </div>
        </div>
      ) : (
        <div
          className="relative w-2.5 h-2.5 bg-sky-400 border border-white rounded-full cursor-help shadow-[0_0_8px_#38bdf8] hover:scale-135 transition-all duration-150"
          style={{ transform: 'translate(-50%, -50%)' }}
          id={`landmark-node-${overlay.id}`}
        >
          <div className="absolute inset-0 bg-sky-400 rounded-full animate-ping opacity-60"></div>
        </div>
      )}
    </div>
  );
}
