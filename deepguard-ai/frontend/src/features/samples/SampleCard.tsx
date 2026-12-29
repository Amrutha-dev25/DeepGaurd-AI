import type { MediaReport } from '../../types/media';
import { confidencePercent, VERDICT_STYLES } from '../../utils/verdictStyles';

interface SampleCardProps {
  sample: MediaReport;
  onOpen: (sample: MediaReport) => void;
}

export default function SampleCard({ sample, onOpen }: SampleCardProps) {
  const style = VERDICT_STYLES[sample.class];

  return (
    <div
      className="bg-gray-900/25 border border-gray-900 rounded-2xl overflow-hidden hover:scale-[1.02] hover:border-cyan-500/20 hover:shadow-[0_8px_30px_rgba(6,182,212,0.06)] transition-all duration-300 flex flex-col justify-between h-full"
    >
      {/* Media Image preview */}
      <div className="relative aspect-video w-full overflow-hidden bg-black border-b border-gray-900">
        <img
          src={sample.url}
          alt={sample.title}
          referrerPolicy="no-referrer"
          className="w-full h-full object-cover opacity-75 group-hover:scale-105 transition-all duration-500"
        />
        <span className={`absolute top-4 right-4 text-[9px] font-mono font-extrabold px-3 py-1 bg-black/80 rounded-full uppercase border ${style.cardBadgeClass}`}>
          EXAMPLE: {style.cardLabel}
        </span>

        <div className="absolute bottom-4 left-4 right-4 z-10">
          <span className="text-[10px] font-mono font-semibold tracking-wider text-cyan-400 uppercase">
            {sample.category}
          </span>
          <h3 className="text-base font-bold text-white mt-0.5">
            {sample.title}
          </h3>
        </div>
        <div className="absolute inset-0 bg-gradient-to-t from-black via-transparent to-transparent opacity-80" />
      </div>

      {/* Brief findings copy & Action bar */}
      <div className="p-6 space-y-4 flex flex-col justify-between flex-1">
        <p className="text-xs text-gray-400 leading-relaxed line-clamp-2">
          {sample.explanation}
        </p>

        <div className="flex items-center gap-3 text-[11px] font-mono pl-3 border-l-2 border-cyan-800">
          <span className="text-gray-500">EXAMPLE SCORE:</span>
          <span className={`${style.cardConfidenceClass} font-bold`}>
            {confidencePercent(sample)}% (invented)
          </span>
        </div>

        <div className="pt-4 border-t border-gray-900/80 flex items-center justify-between gap-4">
          <span className="text-[10px] text-gray-500 font-mono tracking-wider">FILE_INDEX: {sample.id.substring(7, 13).toUpperCase() || sample.id}</span>
          <button
            onClick={() => onOpen(sample)}
            className="px-4.5 py-2.5 bg-gray-950 hover:bg-cyan-950 hover:text-cyan-400 border border-gray-800 hover:border-cyan-800 text-xs font-bold text-cyan-400 rounded-xl transition-all duration-300"
            id={`view-report-sample-${sample.id}`}
          >
            View Example
          </button>
        </div>
      </div>
    </div>
  );
}
