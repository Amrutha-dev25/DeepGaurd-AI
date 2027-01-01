import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { EXTERNAL_SERVICES } from '../../src/features/upload/externalServices';

const consent = readFileSync(new URL('../../../backend/app/core/consent.py', import.meta.url), 'utf8');

test('the boxes offer exactly the services and addresses of the backend', () => {
  const names = new Map([...consent.matchAll(/^ {4}([A-Z]+) = "([a-z]+)"$/gm)].map((m) => [m[1], m[2]]));
  const origins = [...consent.matchAll(/ExternalService\.([A-Z]+): "https:\/\/([\w.-]+)"/g)].map((m) => `${names.get(m[1])} ${m[2]}`);
  assert.equal(origins.length, 5);
  assert.deepEqual(EXTERNAL_SERVICES.map((s) => `${s.id} ${s.host}`).sort(), origins.sort());
});

test('each box says what is sent, and whether output of other services is included', () => {
  for (const service of EXTERNAL_SERVICES) {
    assert.ok(service.sends.length > 20 && service.purpose, service.id);
    assert.match(service.fromOthers, service.id === 'sightengine' ? /^No\.$/ : /^Yes\. ./);
  }
  const withOriginal = EXTERNAL_SERVICES.filter((s) => /original picture file, including hidden data .*GPS.*camera.*author.*comments/.test(s.sends));
  assert.deepEqual(withOriginal.map((s) => s.id), ['sightengine', 'nvidia', 'gemini']);
  const withoutPicture = EXTERNAL_SERVICES.filter((s) => s.sends.startsWith('Not the picture.')).map((s) => s.id);
  assert.deepEqual(withoutPicture, ['groq', 'tavily']);
});
