/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import type { MediaReport } from '../../types/media';

const EXAMPLE_NOTE = 'None: this is an invented example. The project does not check where media has been shared.';

// Demonstration content. These results were written by hand, not produced by an analysis.
// Only use kinds of finding that the backend can really produce.
// `isExample` labels their PDF, so it cannot be mistaken for a real report.
export const STATIC_SAMPLES: MediaReport[] = [
  {
    id: 'sample-politician',
    isExample: true,
    title: 'Senate Press Briefing Overlay',
    type: 'video',
    class: 'Fake',
    confidence: 0.946,
    risk: 'High',
    category: 'Political Broadcast',
    url: 'https://images.unsplash.com/photo-1540910419892-4a36d2c3266c?auto=format&fit=crop&q=80&w=1000',
    findings: [
      'Detection service: 95% probability of manipulation',
      'ELA mean difference 2.914, max 71.000.',
      'Noise variance (Laplacian) is 96.40.',
      'Video: 312 frames, brightness=104.22, motion=3.87.',
    ],
    explanation: 'Invented summary: the detection service scored one or more frames as likely manipulated. The other measurements describe the video and do not decide the result.',
    checkCirculating: EXAMPLE_NOTE,
    overlays: []
  },
  {
    id: 'sample-portrait',
    isExample: true,
    title: 'Synthetic Profile Portrait',
    type: 'image',
    class: 'Fake',
    confidence: 0.892,
    risk: 'Medium',
    category: 'Identity Profile',
    url: 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?auto=format&fit=crop&q=80&w=1000',
    findings: [
      'Detection service: 89% probability of AI generation',
      'Found 0 EXIF tag(s). No known editing or AI-generation markers found.',
      'Noise variance (Laplacian) is 41.75.',
      'Detected 1 face(s) in the media.',
    ],
    explanation: 'Invented summary: the detection service scored this image as likely AI-generated. The other measurements describe the file and do not decide the result.',
    checkCirculating: EXAMPLE_NOTE,
    overlays: [
      {
        id: 'por-1',
        type: 'anomaly',
        x: 23,
        y: 20,
        w: 50,
        h: 55,
        label: 'ELA Anomaly',
        description: 'Invented area with the highest ela values. It is not evidence of manipulation.'
      },
      {
        id: 'por-2',
        type: 'anomaly',
        x: 60,
        y: 12,
        w: 30,
        h: 30,
        label: 'High-Frequency Noise',
        description: 'Invented area with the highest wavelet_hh values. It is not evidence of manipulation.'
      },
    ]
  },
  {
    id: 'sample-news',
    isExample: true,
    title: 'Mayor Jane Reed Broadcast',
    type: 'video',
    class: 'Real',
    confidence: 0.974,
    risk: 'Low',
    category: 'Press Recording',
    url: 'https://images.unsplash.com/photo-1573496359142-b8d87734a5a2?auto=format&fit=crop&q=80&w=1000',
    findings: [
      'Detection service: 3% probability of manipulation',
      'Compression artifacts are uniform (mean diff 0.842).',
      'Noise variance (Laplacian) is 188.03.',
      'Video: 450 frames, brightness=121.60, motion=2.15.',
    ],
    explanation: 'Invented summary: the detection service found no signs of manipulation in the frames it checked. This does not prove that the video is authentic.',
    checkCirculating: EXAMPLE_NOTE,
    overlays: []
  },
  {
    id: 'sample-selfie',
    isExample: true,
    title: 'Selfie Blend Composite',
    type: 'image',
    class: 'Fake',
    confidence: 0.765,
    risk: 'Medium',
    category: 'Composite Media',
    url: 'https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?auto=format&fit=crop&q=80&w=1000',
    findings: [
      'Detection service: 77% probability of manipulation',
      'ELA mean difference 3.306, max 88.000.',
      'Found 24 EXIF tag(s). Editing software detected: photoshop.',
      'No significant duplicate regions detected.',
    ],
    explanation: 'Invented summary: the detection service scored this image as likely manipulated, and its metadata names an image editor. An editor in the metadata does not prove manipulation.',
    checkCirculating: EXAMPLE_NOTE,
    overlays: [
      {
        id: 's-1',
        type: 'anomaly',
        x: 35,
        y: 60,
        w: 30,
        h: 20,
        label: 'ELA Anomaly',
        description: 'Invented area with the highest ela values. It is not evidence of manipulation.'
      },
    ]
  }
];
