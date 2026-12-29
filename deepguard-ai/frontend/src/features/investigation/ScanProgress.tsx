import { Cpu } from 'lucide-react';

interface ScanProgressProps {
  progress: number;
}

export default function ScanProgress({ progress }: ScanProgressProps) {
  return (
    <div className="bg-gray-950 border border-cyan-900/40 p-6 rounded-2xl space-y-4 shadow-xl">
      <div className="flex justify-between items-center text-xs">
        <span className="font-semibold text-cyan-400 uppercase font-mono tracking-widest flex items-center gap-1.5">
          <Cpu className="w-4 h-4 animate-spin text-cyan-400" />
          Analyzing File...
        </span>
        <span className="font-mono text-gray-400">{progress}%</span>
      </div>
      <div className="w-full bg-gray-900 h-2.5 rounded-full overflow-hidden">
        <div className="bg-cyan-500 h-full transition-all duration-100" style={{ width: `${progress}%` }} />
      </div>
    </div>
  );
}
