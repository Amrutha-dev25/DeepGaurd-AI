import assert from 'node:assert/strict';
import { test } from 'node:test';
import { classifyVerdict, safeConfidence } from '../../src/utils/verdict';

test('valid verdicts are shown correctly in any case', () => {
  for (const [raw, expected] of [
    ['real', 'Real'], ['REAL', 'Real'], [' Real ', 'Real'],
    ['fake', 'Fake'], ['FAKE', 'Fake'], ['Fake\n', 'Fake'],
    ['inconclusive', 'Inconclusive'], ['INCONCLUSIVE', 'Inconclusive'], ['error', 'Inconclusive'],
  ]) {
    assert.equal(classifyVerdict(raw).suspectClass, expected, raw);
  }
});

test('missing or unknown verdicts are never shown as Real', () => {
  for (const raw of [undefined, null, '', 'maybe', 'authentic', 'not real', 1, true, {}, ['real'], 'constructor', '__proto__']) {
    const shown = classifyVerdict(raw);
    assert.equal(shown.suspectClass, 'Inconclusive', String(raw));
    assert.equal(shown.risk, 'Medium');
    assert.equal(shown.recognised, false);
  }
});

test('invalid confidence is shown as zero', () => {
  assert.equal(safeConfidence(0.78), 0.78);
  for (const raw of [undefined, null, NaN, 'high', '0.9', -1, 95, Infinity]) assert.equal(safeConfidence(raw), 0);
});
