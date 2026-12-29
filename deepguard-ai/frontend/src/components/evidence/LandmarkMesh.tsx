import type { AnalysisOverlay } from '../../types/media';

interface LandmarkMeshProps {
  overlays: AnalysisOverlay[];
}

/** Dashed lines joining nearby landmark points. */
export default function LandmarkMesh({ overlays }: LandmarkMeshProps) {
  const landmarks = overlays.filter((o) => o.type === 'landmark');
  if (landmarks.length < 2) return null;

  return (
    <svg className="absolute inset-0 w-full h-full pointer-events-none" xmlns="http://www.w3.org/2000/svg">
      {landmarks.map((l1, i) =>
        landmarks.slice(i + 1).map((l2) => {
          const dx = Math.abs(l1.x - l2.x);
          const dy = Math.abs(l1.y - l2.y);
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < 40) {
            return (
              <line
                key={`${l1.id}-${l2.id}`}
                x1={`${l1.x}%`}
                y1={`${l1.y}%`}
                x2={`${l2.x}%`}
                y2={`${l2.y}%`}
                className="stroke-sky-400/40 dark:stroke-sky-400/30 stroke-[1]"
                strokeDasharray="2 3"
              />
            );
          }
          return null;
        })
      )}
    </svg>
  );
}
