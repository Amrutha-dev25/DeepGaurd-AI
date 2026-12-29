import { Activity, Grid3x3, ShieldAlert, Triangle, Waves } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type { DiagnosticImages } from '../../types/api';
import type { AnalysisOverlay } from '../../types/media';

export type LayerId = AnalysisOverlay['type'];
export type DiagnosticId = 'ela' | 'fft' | 'edges' | 'wavelet' | 'dct';

interface Control {
  buttonId: string;
  label: string;
  icon: LucideIcon;
  activeClass: string;
}

/** Marker layers drawn on top of the media. The backend only produces `anomaly` regions. */
export const LAYER_CONTROLS: (Control & { id: LayerId })[] = [
  {
    id: 'anomaly',
    buttonId: 'toggle-anomalies-btn',
    label: 'Peak Areas',
    icon: ShieldAlert,
    activeClass: 'bg-rose-50 dark:bg-rose-950/20 border-rose-200 dark:border-rose-950/30 text-rose-700 dark:text-rose-400',
  },
];

/** Pictures computed by the backend. `image` is the key in `diagnostic_images`. */
export const DIAGNOSTIC_CONTROLS: (Control & {
  id: DiagnosticId;
  title: string;
  image: keyof DiagnosticImages;
})[] = [
  {
    id: 'ela',
    buttonId: 'toggle-ela-btn',
    label: 'Error Level (ELA)',
    title: 'Error Level Analysis',
    image: 'ela',
    icon: Activity,
    activeClass: 'bg-purple-50 dark:bg-purple-950/20 border-purple-200 dark:border-purple-950/30 text-purple-700 dark:text-purple-400',
  },
  {
    id: 'fft',
    buttonId: 'toggle-fft-btn',
    label: 'FFT Spectrum',
    title: 'FFT Spectrum',
    image: 'fft',
    icon: Waves,
    activeClass: 'bg-indigo-50 dark:bg-indigo-950/20 border-indigo-200 dark:border-indigo-950/30 text-indigo-700 dark:text-indigo-400',
  },
  {
    id: 'edges',
    buttonId: 'toggle-edges-btn',
    label: 'Edge Detection',
    title: 'Edge Detection',
    image: 'edges_canny',
    icon: Grid3x3,
    activeClass: 'bg-amber-50 dark:bg-amber-950/20 border-amber-200 dark:border-amber-950/30 text-amber-700 dark:text-amber-400',
  },
  {
    id: 'wavelet',
    buttonId: 'toggle-wavelet-btn',
    label: 'Wavelet HH',
    title: 'Wavelet HH Band',
    image: 'wavelet_hh',
    icon: Triangle,
    activeClass: 'bg-emerald-50 dark:bg-emerald-950/20 border-emerald-200 dark:border-emerald-950/30 text-emerald-700 dark:text-emerald-400',
  },
  {
    id: 'dct',
    buttonId: 'toggle-dct-btn',
    label: 'DCT Coefficients',
    title: 'DCT Coefficients',
    image: 'dct',
    icon: Grid3x3,
    activeClass: 'bg-cyan-50 dark:bg-cyan-950/20 border-cyan-200 dark:border-cyan-950/30 text-cyan-700 dark:text-cyan-400',
  },
];
