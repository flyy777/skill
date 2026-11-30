import assert from 'node:assert/strict';
import test from 'node:test';
import {runInNewContext} from 'node:vm';
import {checkTranscript} from './browser-transcript.mjs';
import {acquireCaptions} from './acquire-captions.mjs';

const videoId = 'xms3J-n2Vis';

test('A legacy direct-audio request cannot fall through to platform captions', async () => {
  const browser = {open: () => assert.fail('Direct audio must not open a browser')};
  await assert.rejects(acquireCaptions(browser, 'not-a-video', {audioOnly: true}), {
    name: 'TypeError',
    message: /transcribe run URL --audio-only/,
  });
});

const state = {
  video_id: videoId, player_video_id: videoId, url: `https://www.youtube.com/watch?v=${videoId}`,
  title: 'Target', playability: 'OK', ad_showing: false, description_expanded: true,
  media_ready: true, duration: 6303, segments: [],
};
const menu = {
  video_id: videoId, ad_showing: false, media_ready: true, open: true,
  items: ['Playback speed Normal', 'Quality Auto'], cc_unavailable: true,
};

// Browser boundary fixture: page reads follow the real description -> settings -> final-state sequence.
// Every observation invalidates earlier element IDs, as YouTube re-rendering does.
function tabFixture(initial = state, playerMenu = menu, final = initial) {
  let generation = 0;
  let settingsRequested = false;
  const reads = [initial, ...(initial.playability === 'OK' && !initial.ad_showing
    && initial.player_video_id === videoId && initial.media_ready ? [playerMenu] : []), final];
  return {
    async evaluate() {
      assert.ok(reads.length, 'Unexpected page read');
      return structuredClone(reads.shift());
    },
    async observe(options) {
      generation++;
      settingsRequested = Boolean(options?.selector);
      return {elements: settingsRequested
        ? [{id: generation, role: 'button', name: 'Settings', states: ['expanded=false']}] : []};
    },
    id(id) {
      return {async click() {
        assert.equal(id, generation, 'A stale ID could activate an unrelated player control');
        assert.ok(settingsRequested, 'Settings must be scoped to the target player');
      }};
    },
    async hover() {},
    async run() { throw new Error('Transcript entry wait timed out'); },
    async waitForSelector() {},
    async requests() { return []; },
  };
}

test('Blocked, ad, wrong-video and unready players cannot be declared captionless', async t => {
  for (const override of [
    {playability: 'LOGIN_REQUIRED'}, {ad_showing: true},
    {player_video_id: 'dQT-z0FBhzE'}, {media_ready: false},
  ]) {
    await t.test(JSON.stringify(override), async () => {
      const tab = tabFixture({...state, ...override});
      tab.hover = async () => assert.fail('Must not operate an unverified target player');
      const {evidence, captured} = await checkTranscript(tab, videoId);
      assert.equal(captured, null);
      assert.equal(evidence.browser_checks.target_player_captions, 'unverified');
      assert.equal(evidence.caption_inventory_status, 'unknown');
      assert.equal(evidence.status, override.playability ? 'access_blocked' : 'needs_player_check');
    });
  }
});

test('Only a verified menu plus unavailable CC yields session-local unavailability', async () => {
  const {evidence} = await checkTranscript(tabFixture(), videoId);
  assert.equal(evidence.status, 'platform_captions_unavailable');
  assert.equal(evidence.browser_checks.target_player_captions, 'not_offered_in_current_player');
});

test('An offered subtitle track with no timedtext body still requires capture', async () => {
  const {evidence, captured} = await checkTranscript(tabFixture(state, {
    ...menu, cc_unavailable: false, items: [...menu.items, 'Subtitles/CC Off'],
  }), videoId);
  assert.equal(captured, null);
  assert.equal(evidence.status, 'needs_player_check');
  assert.equal(evidence.browser_checks.target_player_captions, 'available_needs_capture');
  assert.equal(evidence.caption_inventory_status, 'unknown');
});

test('A closed settings menu or playback transition invalidates absence evidence', async t => {
  for (const [label, playerMenu, final] of [
    ['closed menu', {...menu, open: false}, state],
    ['ad after check', menu, {...state, ad_showing: true}],
    ['authentication after check', menu, {...state, playability: 'LOGIN_REQUIRED'}],
  ]) {
    await t.test(label, async () => {
      const {evidence} = await checkTranscript(tabFixture(state, playerMenu, final), videoId);
      assert.equal(evidence.status, 'needs_observation');
      assert.equal(evidence.browser_checks.target_player_captions, 'unverified');
      assert.equal(evidence.caption_inventory_status, 'unknown');
    });
  }
});

test('Authentication-blocked playback does not discard an available transcript', async () => {
  const transcriptState = {...state, playability: 'LOGIN_REQUIRED', segments: [
    {time: '0:00', text: 'Opening statement'}, {time: '1:45:00', text: 'Closing statement'},
  ]};
  const {evidence, captured} = await checkTranscript(tabFixture(transcriptState), videoId);
  assert.equal(evidence.status, 'captured');
  assert.deepEqual(captured.segments, transcriptState.segments);
});

test('An already-open modern transcript yields times and text, not accessibility labels', async () => {
  // Execute the production page query against the newer transcript DOM, not a pre-parsed page state.
  const watch = `https://www.youtube.com/watch?v=${videoId}`;
  const makeSegment = (time, spokenTime, text) => {
    const element = {'.ytwTranscriptSegmentViewModelTimestamp': {textContent: ` ${time} `},
      '[role="presentation"]': {textContent: spokenTime},
      'span[role="text"]': {textContent: ` ${text} `}};
    return {querySelector: selector => selector.split(',').map(part => element[part.trim()]).find(Boolean)};
  };
  const modernSegments = [
    makeSegment('0:00', '0 seconds', '论文好不好看AI率'),
    makeSegment('0:07', '7 seconds', '课讲得好不好看抬头率'),
  ];
  const dom = {
    location: {href: watch}, URL,
    window: {ytInitialPlayerResponse: {playabilityStatus: {status: 'LOGIN_REQUIRED'}}},
    document: {
      title: '课堂抬头率',
      querySelector: () => null,
      querySelectorAll: selector => selector.split(',').flatMap(part =>
        part.trim() === 'transcript-segment-view-model' ? modernSegments : []),
    },
  };
  const tab = {
    async evaluate(script) { return structuredClone(runInNewContext(script, dom)); },
    async observe() { return {elements: []}; },
    async requests() { return []; },
  };
  const {evidence, captured} = await checkTranscript(tab, videoId);
  assert.deepEqual(captured?.segments, [
    {time: '0:00', text: '论文好不好看AI率'},
    {time: '0:07', text: '课讲得好不好看抬头率'},
  ]);
  assert.equal(evidence.status, 'captured');
  assert.equal(evidence.coverage, 'not_verified');
});
