// Exercise the real editor rather than sampling its texture helper in isolation.
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import assert from 'node:assert/strict';
const studio = process.env.OPENCINEMA_TEST_URL || 'http://127.0.0.1:8007';
const withFraymus = createRequire(resolve(process.argv[2] || '../Pi-Portrait-Room', 'package.json'));
const { chromium } = withFraymus('playwright');
const folder = resolve('exports/pi-director');
const project = JSON.parse(await readFile(resolve(folder, 'commercial-r3.json'), 'utf8'));
const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader'] });
try {
  const page = await browser.newPage({ viewport: { width: 1500, height: 1050 } });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(studio + '/?project=' + project.project_id);
  await page.getByText('Make time', { exact: false }).first().waitFor();
  const canvas = page.locator('.center-stage canvas').first();
  const seek = async (seconds) => {
    await page.locator('.transport input[type=range]').evaluate((el, value) => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, String(value));
      el.dispatchEvent(new Event('input', { bubbles: true }));
    }, seconds);
    await page.waitForFunction((value) =>
      Math.abs(parseFloat(document.querySelector('.transport .tc').textContent) - value) < .06, seconds);
  };
  await seek(1.05);
  const before = await canvas.screenshot();
  await seek(1.40);
  const blink = await canvas.screenshot();
  assert(!before.equals(blink), 'The actual viewport should update at the blink cue');
  await page.screenshot({ path: resolve(folder, 'editor.png') });
  await page.getByRole('button', { name: 'Play', exact: false }).first().click();
  await page.waitForFunction(() => {
    const audio = document.querySelector('.studio-shell > audio');
    return audio && !audio.paused && audio.currentTime > 1.5;
  });
  const drift = await page.evaluate(() => Math.abs(document.querySelector('.studio-shell > audio').currentTime -
    parseFloat(document.querySelector('.transport .tc').textContent)));
  assert(drift < .15, 'Native timeline should follow audio');
  await page.getByRole('button', { name: 'Pause', exact: false }).first().click();
  await seek(12.75);
  await page.getByText('Find us at the Saturday market', { exact: true }).waitFor();
  const portable = await browser.newPage();
  await portable.goto(studio + '/?project=' + project.project_id);
  await portable.getByText('Make time', { exact: false }).first().waitFor();
  await portable.getByLabel('Open project', { exact: true }).setInputFiles(resolve(folder, 'muse-native.json'));
  await portable.getByText('Supplied Muse atlas', { exact: false }).first().waitFor();
  await portable.getByRole('button', { name: 'Render', exact: true }).click();
  await portable.getByLabel('Export renderer ground truth').check();
  const rendered = portable.waitForResponse(r => r.url().endsWith('/render/mp4'), { timeout: 75000 });
  await portable.getByRole('button', { name: 'Render Native MP4' }).click();
  const reply = await (await rendered).json();
  assert.equal(reply.render.frames, 120);
  const truth = await (await fetch(studio + reply.render.ground_truth_url)).text();
  assert.equal(truth.trim().split('\n').length, 121);
  const codecs = execFileSync('ffprobe', ['-v','error','-show_entries','stream=codec_name','-of','csv=p=0',
    studio + reply.render.download_url], {encoding:'utf8'});
  assert.match(codecs, /h264[\r\n]+aac/);
  assert.deepEqual(errors, []);
  await writeFile(resolve(folder, 'editor-verification.json'), JSON.stringify({
    project: project.project_id, realViewportFrameChanges: true, audioClockDriftMs: Math.round(drift*1000),
    finalTitleVisibleAfterSeek: true, portableImport: true, nativeApiFrames: 120, groundTruthRows: 120, uncaughtErrors: errors,
  }, null, 2));
  console.log('Three.js playback, voice clock and final title verified');
} finally {
  await browser.close();
}
