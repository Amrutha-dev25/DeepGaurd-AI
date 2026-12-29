import { useState } from 'react';
import { Layers, RefreshCw } from 'lucide-react';
import type { AnalysisOverlay, MediaReport } from '../../types/media';
import DiagnosticButton from './DiagnosticButton';
import { DIAGNOSTIC_CONTROLS, LAYER_CONTROLS } from './diagnostics';
import type { DiagnosticId, LayerId } from './diagnostics';
import LandmarkMesh from './LandmarkMesh';
import OverlayMarker from './OverlayMarker';
import OverlayTooltip from './OverlayTooltip';

interface InteractiveViewerProps {
  media: MediaReport;
  /** Replays the scan animation. No new analysis is run. */
  onReScan?: () => void;
}

/** Shows the media with its markers. Give it a `key` so each report starts fresh. */
export default function InteractiveViewer({ media, onReScan }: InteractiveViewerProps) {
  const [visibleLayers, setVisibleLayers] = useState<Record<LayerId, boolean>>({
    landmark: true,
    anomaly: true,
    light_vector: false,
  });
  const [diagnosticId, setDiagnosticId] = useState<DiagnosticId | null>(null);
  const [hoveredOverlay, setHoveredOverlay] = useState<AnalysisOverlay | null>(null);

  const diagnostic = DIAGNOSTIC_CONTROLS.find((control) => control.id === diagnosticId);
  const diagnosticImage = diagnostic ? media.diagnosticImages?.[diagnostic.image] : undefined;

  const toggleLayer = (id: LayerId) => {
    setVisibleLayers((layers) => ({ ...layers, [id]: !layers[id] }));
    setDiagnosticId(null);
  };

  return (
    <div className="bg-white dark:bg-gray-900 rounded-2xl border border-gray-200 dark:border-gray-800 p-4 shadow-sm flex flex-col transition-colors duration-300">
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center space-x-2">
          <span className="text-xs font-semibold uppercase tracking-wider bg-sky-100 dark:bg-sky-950/50 text-sky-700 dark:text-sky-450 px-2 py-0.5 rounded-md">
            Digital Exhibit
          </span>
          <span className="text-sm font-semibold text-gray-800 dark:text-gray-250 truncate max-w-[200px] md:max-w-[300px]">
            {media.title}
          </span>
        </div>

        {onReScan && <button
          onClick={onReScan}
          className="flex items-center space-x-1.5 text-xs text-gray-500 hover:text-sky-600 dark:hover:text-sky-400 font-medium transition"
          id="re-scan-btn"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Replay Animation</span>
        </button>}
      </div>

      <div className="relative overflow-hidden rounded-xl bg-black aspect-video flex items-center justify-center border border-gray-150 dark:border-gray-800">
        {/* Main Media Render — video or image */}
        {media.type === 'video' ? (
          <video
            src={media.url}
            controls
            className="w-full h-full object-cover transition-all duration-300"
          >
            Your browser does not support the video element.
          </video>
        ) : (
          <img
            src={media.url}
            alt={media.title}
            referrerPolicy="no-referrer"
            className="w-full h-full object-cover transition-all duration-300"
          />
        )}

        {/* Diagnostic overlay image (actual base64 from backend) */}
        {diagnostic && diagnosticImage && (
          <img
            src={`data:image/jpeg;base64,${diagnosticImage}`}
            alt={diagnostic.title}
            className="absolute inset-0 w-full h-full object-cover opacity-70 mix-blend-screen"
          />
        )}

        {/* Interactive overlays, hidden while a diagnostic image is shown */}
        {!diagnostic && (
          <>
            {visibleLayers.landmark && <LandmarkMesh overlays={media.overlays} />}
            {media.overlays
              .filter((overlay) => visibleLayers[overlay.type])
              .map((overlay) => (
                <OverlayMarker key={overlay.id} overlay={overlay} onHover={setHoveredOverlay} />
              ))}
            {hoveredOverlay && <OverlayTooltip overlay={hoveredOverlay} />}
          </>
        )}
      </div>

      {/* Forensic Lens Controls */}
      <div className="mt-4 border-t border-gray-100 dark:border-gray-800 pt-4">
        <p className="text-xs font-semibold text-gray-600 dark:text-gray-400 mb-2.5 uppercase tracking-wider flex items-center gap-1">
          <Layers className="w-3.5 h-3.5 text-gray-400" />
          Interactive Diagnostics
        </p>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          {LAYER_CONTROLS.map((layer) => (
            <DiagnosticButton
              key={layer.id}
              id={layer.buttonId}
              label={layer.label}
              icon={layer.icon}
              activeClass={layer.activeClass}
              isActive={visibleLayers[layer.id] && !diagnostic}
              onClick={() => toggleLayer(layer.id)}
            />
          ))}
          {DIAGNOSTIC_CONTROLS.map((control) => (
            <DiagnosticButton
              key={control.id}
              id={control.buttonId}
              label={control.label}
              icon={control.icon}
              activeClass={control.activeClass}
              isActive={diagnosticId === control.id}
              onClick={() => setDiagnosticId(diagnosticId === control.id ? null : control.id)}
            />
          ))}
        </div>

        {/* Active diagnostic label */}
        {diagnostic && (
          <div className="mt-2 px-3 py-1.5 bg-gray-100 dark:bg-gray-950 rounded-lg">
            <p className="text-[11px] font-mono text-gray-500 dark:text-gray-400">
              Viewing: <span className="font-semibold text-gray-700 dark:text-gray-300">{diagnostic.title}</span>
              {diagnosticImage ? ' — actual computed overlay from preprocessing pipeline' : ' — not available for this image'}
            </p>
          </div>
        )}

        <p className="text-[10px] text-gray-400 dark:text-gray-500 mt-2 italic">
          Boxes mark the highest measured values and appear on nearly every analysed image. They are not evidence of manipulation. Hover over a box for details.
        </p>
      </div>
    </div>
  );
}
