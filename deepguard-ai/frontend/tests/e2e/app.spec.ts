/**
 * Browser tests against the real backend in offline mode. It measures files but
 * has no detector, so real uploads must always end as "inconclusive, 0%".
 */

import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { MISLEADING_WORDING } from '../misleadingWording';

const path = (relative: string) => fileURLToPath(new URL(relative, import.meta.url));
const IMAGE = path('./test_fixtures/sample.jpg');
const VIDEO = path('../../../backend/tests/test_video.mp4');

const UNSUPPORTED_CLAIMS = /military|blockchain|encrypt|cryptograph|decrypt|certifi|secure/i;

const reportPanel = (page: Page) => page.locator('#test-report-panel-container');

async function openWorkbench(page: Page) {
  await page.goto('/');
  await page.click('#nav-link-test');
  await expect(page.getByText('Upload Digital Evidence')).toBeVisible();
}

async function upload(page: Page, file: string | { name: string; mimeType: string; buffer: Buffer }) {
  await page.setInputFiles('input[type="file"]', file);
}

async function replyWith(page: Page, body: object) {
  await page.route('**/api/analyze', (route) => route.fulfill({ json: body, headers: { 'access-control-allow-origin': '*' } }));
}

test('image upload: real measurements, honest inconclusive result', async ({ page }) => {
  await openWorkbench(page);
  await upload(page, IMAGE);
  await expect(page.getByText('Analyzing File')).toBeVisible();

  const report = reportPanel(page);
  await expect(report).toBeVisible({ timeout: 60_000 });
  await expect(report).toContainText('INCONCLUSIVE');
  await expect(report).toContainText('No authenticity analysis was performed');
  await expect(report).toContainText('accuracy has not yet been independently validated');
  await expect(report.getByText('0%', { exact: true })).toBeVisible();

  for (const id of ['ela', 'fft', 'edges', 'wavelet', 'dct']) {
    await page.click(`#toggle-${id}-btn`);
    await expect(report).toContainText('actual computed overlay');
    await expect(report.locator('img[src^="data:image/jpeg"]')).toBeVisible();
  }

  // Only layers the backend can fill have a button.
  await expect(page.locator('#toggle-anomalies-btn')).toBeVisible();
  await expect(page.locator('#toggle-landmarks-btn, #toggle-lighting-btn')).toHaveCount(0);
  await expect(report).toContainText('They are not evidence of manipulation');

  // The report is still there after visiting another page.
  await page.click('#nav-link-home');
  await page.click('#nav-link-test');
  await expect(reportPanel(page)).toBeVisible();
});

test('video upload shows a video player', async ({ page }) => {
  await openWorkbench(page);
  await upload(page, VIDEO);
  await expect(reportPanel(page)).toBeVisible({ timeout: 80_000 });
  await expect(reportPanel(page).locator('video')).toHaveAttribute('controls', '');
  await expect(reportPanel(page)).toContainText('INCONCLUSIVE');
});

test('a real PDF shows the file hash and makes no security or certification claim', async ({ page }) => {
  const sha256 = 'ab12'.repeat(16);
  await replyWith(page, { verdict: 'real', confidence: 0.9, hash: { sha256, phash: '' }, analysis_summary: 'Summary.' });
  await openWorkbench(page);
  await upload(page, IMAGE);
  await expect(reportPanel(page)).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent('download'), page.click('#export-pdf-report-trigger-btn')]);
  expect(download.suggestedFilename()).toMatch(/^Forensics-Report-.*-Real\.pdf$/);

  const pdf = readFileSync(await download.path(), 'latin1');
  expect(pdf).toContain('SHA-256 HASH OF THE ANALYSED FILE');
  expect(pdf).toContain(sha256);
  expect(pdf).toContain('AUTOMATED RESULT, NOT CERTIFIED EVIDENCE');
  expect(pdf.replace('NOT CERTIFIED EVIDENCE', '')).not.toMatch(UNSUPPORTED_CLAIMS);
  expect(pdf).toContain('NO MANIPULATION DETECTED BY THE CONFIGURED CHECKS');
  expect(pdf).toContain('not proof that the file is authentic');
  expect(pdf).not.toMatch(MISLEADING_WORDING);
  expect(pdf).not.toMatch(/HASH_ID|SEAL/);
});

test('a file the backend rejects shows its reason, and can be retried', async ({ page }) => {
  await openWorkbench(page);
  const broken = { name: 'broken.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('not an image') };
  await upload(page, broken);
  await expect(page.getByRole('alert')).toContainText('corrupted or not a valid media file');
  await expect(reportPanel(page)).toHaveCount(0);

  await upload(page, IMAGE);
  await expect(page.getByRole('alert')).toHaveCount(0);
  await expect(reportPanel(page)).toBeVisible({ timeout: 60_000 });
});

test('a failed analysis does not leave the previous report on screen', async ({ page }) => {
  await replyWith(page, { verdict: 'real', confidence: 0.9 });
  await openWorkbench(page);
  await upload(page, IMAGE);
  await expect(reportPanel(page)).toContainText('No manipulation detected by the configured checks');

  await page.route('**/api/analyze', (route) => route.abort());
  await upload(page, IMAGE);
  await expect(page.getByRole('alert')).toContainText('Cannot reach the analysis server');
  await expect(reportPanel(page)).toHaveCount(0);
});

for (const [verdict, shown] of [['FAKE', 'DEEPFAKE DETECTED'], ['real', 'No manipulation detected by the configured checks'], ['maybe', 'INCONCLUSIVE'], [null, 'INCONCLUSIVE'], ['error', 'INCONCLUSIVE']] as const) {
  test(`verdict ${JSON.stringify(verdict)} is shown as ${shown}`, async ({ page }) => {
    await replyWith(page, { verdict, confidence: 0.9 });
    await openWorkbench(page);
    await upload(page, IMAGE);
    await expect(reportPanel(page)).toContainText(shown);
    await expect(reportPanel(page)).not.toContainText(MISLEADING_WORDING);
    await expect(page.locator('#assessment-note')).toBeVisible();
    await expect(page.locator('#assessment-note')).toContainText('not proof that the file is authentic');
  });
}

test('unsupported file types are explained, and links are not invited', async ({ page }) => {
  await openWorkbench(page);
  await upload(page, { name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('x') });
  await expect(page.getByRole('alert')).toContainText('Unsupported file format');
  await expect(page.locator('main')).toContainText('URL analysis is not currently supported');
  await expect(page.locator('main')).not.toContainText(/paste/i);
  await expect(page.locator('input[type="url"]')).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Submit' })).toBeDisabled();
});

test('files the backend would refuse are stopped before upload', async ({ page }) => {
  let requests = 0;
  page.on('request', (request) => { if (request.url().includes('/api/analyze')) requests += 1; });
  await openWorkbench(page);
  await expect(page.getByText('Supports JPG, PNG, WEBP, MP4 (up to 100MB)')).toBeVisible();
  await expect(page.locator('input[type="file"]')).toHaveAttribute('accept', 'image/jpeg,image/png,image/webp,video/mp4');
  await upload(page, { name: 'clip.webm', mimeType: 'video/webm', buffer: Buffer.from('x') });
  await expect(page.getByRole('alert')).toContainText('Unsupported file format');
  await upload(page, { name: 'empty.jpg', mimeType: 'image/jpeg', buffer: Buffer.alloc(0) });
  await expect(page.getByRole('alert')).toContainText('This file is empty');
  expect(requests).toBe(0);
});

test('external services: nothing is ticked, each tick counts alone and for one file only', async ({ page }) => {
  const sent: string[] = [];
  await page.route('**/api/analyze', (route) => {
    const body = route.request().postDataBuffer()?.toString('latin1') ?? '';
    sent.push(body.match(/name="external_services"\r\n\r\n(.*?)\r\n/)?.[1] ?? 'missing');
    return route.fulfill({ json: { verdict: 'inconclusive', confidence: 0 }, headers: { 'access-control-allow-origin': '*' } });
  });
  await openWorkbench(page);
  const boxes = page.locator('#external-services input[type="checkbox"]');
  await expect(boxes).toHaveCount(5);
  for (const box of await boxes.all()) await expect(box).not.toBeChecked();
  await expect(page.locator('#external-services')).toContainText('Output of other services also sent: Yes.');

  await upload(page, IMAGE);
  await expect(reportPanel(page)).toBeVisible();
  await page.getByLabel('Send to Groq').check();
  await expect(page.locator('#external-services input:checked')).toHaveCount(1);
  await page.getByLabel('Send to Sightengine').check();
  await page.getByLabel('Send to Groq').uncheck();
  await upload(page, IMAGE);
  await expect(page.locator('#external-services input:checked')).toHaveCount(0);
  await expect(reportPanel(page)).toBeVisible();
  await upload(page, IMAGE);
  await expect.poll(() => sent).toEqual(['', 'sightengine', '']);
});

test('the contact form says it cannot send, and never claims success', async ({ page }) => {
  await page.goto('/');
  await page.click('#nav-link-contact');
  await expect(page.getByRole('alert')).toContainText('Message submission is unavailable');
  await expect(page.getByRole('button', { name: 'Submission Unavailable' })).toBeDisabled();
  await expect(page.locator('textarea')).toBeDisabled();
  await expect(page.locator('main')).not.toContainText(/success|ticket/i);
});

test('no page makes a security, certification or unsupported feature claim, or invites links', async ({ page }) => {
  await page.goto('/');
  for (const tab of ['home', 'samples', 'test', 'contact']) {
    await page.click(`#nav-link-${tab}`);
    await page.waitForTimeout(600); // page transition
    await expect(page.locator('body')).not.toContainText(UNSUPPORTED_CLAIMS);
    await expect(page.locator('body')).not.toContainText(MISLEADING_WORDING);
    await expect(page.locator('body')).not.toContainText(/paste/i);
  }
});

test('the home page makes no accuracy claim', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('main')).toContainText('Detection accuracy has not yet been independently validated');
  await expect(page.locator('#home-stats-matrix')).toContainText('Not validated');
  await expect(page.locator('main')).not.toContainText('%');
  await expect(page.locator('#home-stats-matrix').getByText('Illustrative example')).toHaveCount(3);
});

test('sample reports are labelled as invented examples, including their PDF', async ({ page }) => {
  await page.goto('/');
  await page.click('#hero-view-samples-btn');
  await expect(page.locator('main')).toContainText('none of them is a genuine detection');
  await expect(page.locator('#certified-samples-grid').getByText('EXAMPLE:')).toHaveCount(4);
  await expect(page.locator('main')).not.toContainText(/certified|accuracy/i);
  await page.click('#view-report-sample-sample-news');
  await expect(page.getByText('ILLUSTRATIVE EXAMPLE, NOT A GENUINE DETECTION')).toBeVisible();
  await expect(page.locator('body')).not.toContainText(MISLEADING_WORDING);
  const [download] = await Promise.all([page.waitForEvent('download'), page.click('text=Download Example')]);
  expect(download.suggestedFilename()).toMatch(/^Example-Report-/);
  const pdf = readFileSync(await download.path(), 'latin1');
  expect(pdf).toContain('INVENTED EXAMPLE, NOT A DETECTION');
  expect(pdf).not.toMatch(UNSUPPORTED_CLAIMS);
  expect(pdf).not.toMatch(MISLEADING_WORDING);
  await page.click('text=Close Example');
  await expect(page.getByText('ILLUSTRATIVE EXAMPLE, NOT A GENUINE DETECTION')).toHaveCount(0);
});
