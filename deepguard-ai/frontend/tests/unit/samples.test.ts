import assert from 'node:assert/strict';
import { test } from 'node:test';
import { STATIC_SAMPLES } from '../../src/features/samples/samples';
import { classifyVerdict } from '../../src/utils/verdict';
import { ASSESSMENT_NOTE, VERDICT_STYLES } from '../../src/utils/verdictStyles';
import { MISLEADING_WORDING } from '../misleadingWording';

test('every sample is marked as an example', () => {
  assert.ok(STATIC_SAMPLES.length > 0);
  for (const sample of STATIC_SAMPLES) assert.equal(sample.isExample, true, sample.id);
});

test('samples only show findings the app can produce', () => {
  assert.doesNotMatch(JSON.stringify(STATIC_SAMPLES), MISLEADING_WORDING);
  for (const overlay of STATIC_SAMPLES.flatMap((sample) => sample.overlays)) assert.equal(overlay.type, 'anomaly');
});

test('a "real" result is never described as proof', () => {
  const { suspectClass, category } = classifyVerdict('real');
  assert.equal(suspectClass, 'Real');
  for (const text of [category, ...Object.values(VERDICT_STYLES.Real).map(String)]) {
    assert.doesNotMatch(text, /genuine|authentic|verified/i);
  }
  assert.match(ASSESSMENT_NOTE, /not proof/);
});
