import assert from 'node:assert/strict';
import { test } from 'node:test';
import { toMediaReport } from '../../src/services/analysisMapper';
import type { BackendAnalysisResponse } from '../../src/types/api';

const image = new File(['x'], 'photo.jpg', { type: 'image/jpeg' });
const video = new File(['x'], 'clip.mp4', { type: 'video/mp4' });

function report(data: Partial<BackendAnalysisResponse>, file = image) {
  return toMediaReport(data as BackendAnalysisResponse, file, 'blob:preview');
}

test('an offline result is inconclusive with zero confidence', () => {
  const shown = report({ verdict: 'inconclusive', confidence: 0, limitations: 'No local detector.' });
  assert.equal(shown.class, 'Inconclusive');
  assert.equal(shown.confidence, 0);
  assert.deepEqual(shown.findings, ['[Limitation] No local detector.']);
});

test('an unknown verdict is never shown as real or with its confidence', () => {
  const shown = report({ verdict: 'genuine?', confidence: 0.99 });
  assert.equal(shown.class, 'Inconclusive');
  assert.equal(shown.confidence, 0);
});

test('an almost empty response still gives a usable report', () => {
  const shown = report({});
  assert.equal(shown.class, 'Inconclusive');
  assert.deepEqual(shown.findings, ['No forensic data available.']);
  assert.deepEqual(shown.overlays, []);
  assert.equal(shown.explanation, 'Forensic analysis completed.');
});

test('conflicts are listed and lead the recommendations', () => {
  const shown = report({ verdict: 'inconclusive', confidence: 0.5, conflicting_evidence: ['a: real', 'b: fake'], recommendations: ['Review.'] });
  assert.deepEqual(shown.findings, ['[Conflict] a: real', '[Conflict] b: fake']);
  assert.match(shown.checkCirculating, /^Conflicting evidence detected: a: real; b: fake\. Review\.$/);
});

test('file details and anomaly regions are carried over', () => {
  const shown = report({ verdict: 'fake', confidence: 0.97, anomaly_regions: [{ x: 1, y: 2, w: 3, h: 4, source: 'ela', intensity: 5 }] }, video);
  assert.equal(shown.type, 'video');
  assert.equal(shown.title, 'clip.mp4');
  assert.equal(shown.url, 'blob:preview');
  assert.equal(shown.overlays[0].label, 'Highlighted Area');
  assert.match(shown.overlays[0].description ?? '', /^Highest ela values in this image \(average 5\)\..* not evidence of manipulation\.$/);
});

test('only a real file hash is carried over', () => {
  const sha256 = 'ab12'.repeat(16);
  assert.equal(report({ hash: { sha256, phash: '' } }).sha256, sha256);
  assert.equal(report({ hash: { sha256: '', phash: '' } }).sha256, undefined);
  assert.equal(report({}).sha256, undefined);
});
