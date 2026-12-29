import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { ACCEPTED_MIME_TYPES, findUploadProblem, LIMITS_TEXT, MAX_FILE_SIZE_MB } from '../../src/features/upload/uploadLimits';

const backend = (file: string) => readFileSync(new URL(`../../../backend/app/${file}`, import.meta.url), 'utf8');
const mimeTypes = (text: string) => [...text.matchAll(/"((?:image|video)\/[\w-]+)"/g)].map((m) => m[1]).sort();
const MB = 1024 * 1024;

test('formats match both backend checks', () => {
  const ours = [...ACCEPTED_MIME_TYPES].sort();
  const routes = backend('api/uploads.py').match(/ALLOWED_MIME_TYPES = \{(.*?)\}/s);
  const settings = backend('core/config.py').match(/allowed_mime_types: list\[str\] = \[(.*?)\]/s);
  assert.ok(routes && settings);
  assert.deepEqual(mimeTypes(routes[1]), ours);
  assert.deepEqual(mimeTypes(settings[1]), ours);
});

test('the size limit matches the backend default', () => {
  const limit = backend('core/config.py').match(/max_file_size_mb: int = (\d+)/);
  assert.equal(Number(limit?.[1]), MAX_FILE_SIZE_MB);
  assert.equal(LIMITS_TEXT, 'Supports JPG, PNG, WEBP, MP4 (up to 100MB)');
});

test('files are refused exactly where the backend refuses them', () => {
  for (const type of ACCEPTED_MIME_TYPES) assert.equal(findUploadProblem({ type, size: 100 * MB }), null);
  assert.match(findUploadProblem({ type: 'image/png', size: 100 * MB + 1 })!, /too large.*100MB/);
  assert.match(findUploadProblem({ type: 'image/png', size: 0 })!, /empty/);
  for (const type of ['video/webm', 'image/gif', 'video/quicktime', 'text/plain', '']) {
    assert.match(findUploadProblem({ type, size: 1 })!, /Unsupported file format/);
  }
});
