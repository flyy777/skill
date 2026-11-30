import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {fileURLToPath} from 'node:url';
import {checkTranscript} from './browser-transcript.mjs';

const cli = fileURLToPath(new URL('./transcribe', import.meta.url));
const exec = promisify(execFile);

// Browser-backed platform caption acquisition only. Audio goes directly through the CLI.
export async function acquireCaptions(browser, url, {
  tab, language, subtitleLanguage, originalOnly, cookiesFromBrowser, outputDir, audioOnly,
} = {}) {
  if (audioOnly !== undefined) {
    throw new TypeError('For direct audio transcription, run transcribe run URL --audio-only in Bash.');
  }
  const args = ['run', url];
  for (const [flag, value] of [
    ['--language', language], ['--subtitle-language', subtitleLanguage],
    ['--cookies-from-browser', cookiesFromBrowser], ['--output-dir', outputDir],
  ]) {
    if (value) args.push(`${flag}=${value}`);
  }
  if (originalOnly) args.push('--original-only');

  let stdout;
  let exitCode = 0;
  try {
    ({stdout} = await exec(cli, args));
  } catch (error) {
    if (!Number.isInteger(error.code)) throw error;
    if (!error.stdout?.trim()) return {exitCode: error.code, detail: error.stderr?.trim() || error.message};
    exitCode = error.code;
    stdout = error.stdout;
  }
  const receipt = JSON.parse(stdout);
  const result = {exitCode, receipt};
  if (exitCode !== 3 || receipt.status !== 'needs_browser') return result;

  const videoId = receipt.browser_helper?.video_id;
  if (!/^[A-Za-z0-9_-]{11}$/.test(videoId ?? '')) throw new Error('Missing target video ID in browser handoff');
  try {
    result.tab = tab ?? await browser.open({
      name: `youtube-captions-${videoId}`,
      url: `https://www.youtube.com/watch?v=${videoId}`,
    });
    result.browserCheck = await checkTranscript(result.tab, videoId);
  } catch (error) {
    result.browserError = error.message;
  }
  return result;
}
