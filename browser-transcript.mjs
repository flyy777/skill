// Runs in omp JavaScript Eval with an already-open BrowserTab. Never reads cookies.
const bodySelector = 'transcript-segment-view-model span[role="text"], ytd-transcript-segment-renderer .segment-text';
const transcriptName = /^(Show transcript|显示文字稿|顯示文字稿|显示转录稿|顯示轉錄稿)\s*$/i;

async function pageState(tab, videoId) {
  const state = await tab.evaluate(`(() => {
    const actual = new URL(location.href).searchParams.get('v');
    const response = window.ytInitialPlayerResponse;
    const player = document.querySelector('#movie_player');
    const description = document.querySelector('#description-inline-expander');
    const media = player?.querySelector('video');
    return {
      video_id: actual,
      url: location.href,
      title: document.title,
      playability: response?.playabilityStatus?.status || null,
      ad_showing: player?.classList.contains('ad-showing') || false,
      description_expanded: description ? description.hasAttribute('is-expanded') : null,
      player_video_id: player?.getVideoData?.()?.video_id || null,
      media_ready: Boolean(media && media.readyState >= 2),
      duration: response?.videoDetails?.videoId === actual && response?.playabilityStatus?.status === 'OK'
        ? Number(response.videoDetails.lengthSeconds) || null : null,
      segments: [...document.querySelectorAll('transcript-segment-view-model, ytd-transcript-segment-renderer')]
        .map(node => ({
          time: (node.querySelector('.ytwTranscriptSegmentViewModelTimestamp, .segment-timestamp')?.textContent || '').trim(),
          text: (node.querySelector('span[role="text"], .segment-text')?.textContent || '').trim(),
        })),
    };
  })()`);
  if (state.video_id !== videoId) throw new Error(`Wrong video: expected ${videoId}, got ${state.video_id}`);
  return state;
}

// Check only the target's ready, non-ad player. A disabled CC button alone is not evidence.
async function checkPlayer(tab, videoId, state) {
  const result = {status: 'unverified', settings_items: [], cc_unavailable: null, issue: null};
  if (state.playability !== 'OK' || state.ad_showing
      || state.player_video_id !== videoId || !state.media_ready) return result;
  try {
    await tab.hover('#movie_player');
    const snapshot = await tab.observe({selector: '#movie_player'});
    const settings = snapshot.elements.filter(e => e.role === 'button'
      && /^(Settings|设置|設定)\s*$/i.test(e.name || ''));
    if (settings.length !== 1) {
      result.issue = `Player settings button count: ${settings.length}; re-observe the target player`;
      return result;
    }
    // Observe and click in the same step; never reuse an ID from the description.
    if (!settings[0].states?.includes('expanded=true')) await tab.id(settings[0].id).click();
    await tab.waitForSelector('#movie_player .ytp-settings-menu .ytp-menuitem', {timeout: 5000});
    const menu = await tab.evaluate(`(() => {
      const player = document.querySelector('#movie_player');
      const cc = player?.querySelector('.ytp-subtitles-button');
      const settings = player?.querySelector('.ytp-settings-button');
      return {
        video_id: player?.getVideoData?.()?.video_id || null,
        ad_showing: player?.classList.contains('ad-showing') || false,
        media_ready: (player?.querySelector('video')?.readyState || 0) >= 2,
        open: settings?.getAttribute('aria-expanded') === 'true',
        items: [...(player?.querySelectorAll('.ytp-settings-menu .ytp-menuitem') || [])]
          .filter(node => node.getClientRects().length)
          .map(node => (node.textContent || '').trim()),
        cc_unavailable: cc ? cc.hasAttribute('disabled')
          || cc.getAttribute('aria-disabled') === 'true'
          || /unavailable|不可用|無法使用|无法使用/i.test(cc.getAttribute('aria-label') || '') : null,
      };
    })()`);
    if (menu.video_id !== videoId || menu.ad_showing || !menu.media_ready || !menu.open || !menu.items.length) {
      result.issue = 'Target player changed or settings menu was not observed; captions remain unverified';
      return result;
    }
    result.settings_items = menu.items;
    result.cc_unavailable = menu.cc_unavailable;
    const offered = menu.items.some(text => /subtitles|captions|字幕/i.test(text));
    result.status = offered ? 'available_needs_capture'
      : menu.cc_unavailable === true ? 'not_offered_in_current_player' : 'unverified';
  } catch (error) {
    result.issue = `Player settings check failed: ${error.message}; re-observe before continuing`;
    await tab.observe();
  }
  return result;
}

// Returns the original in-memory segments separately from a safe, small evidence receipt.
// Captured DOM segments have start times only; this does not certify whole-video coverage.
export async function checkTranscript(tab, videoId) {
  if (!/^[A-Za-z0-9_-]{11}$/.test(videoId)) throw new Error('Expected one YouTube video ID');
  let state = await pageState(tab, videoId);
  let descriptionCheck = 'unverified';
  let issue = null;
  let snapshot = await tab.observe();
  if (!state.segments.length) {
    if (!state.description_expanded) {
      const expand = snapshot.elements.filter(e => e.role === 'button' && /^(more|展开|更多)\s*$/i.test(e.name || ''));
      if (expand.length !== 1) {
        issue = `Description expand button count: ${expand.length}; inspect the page, do not use More actions`;
      } else {
        try {
          await tab.id(expand[0].id).click();
          snapshot = await tab.observe();
          state = await pageState(tab, videoId);
        } catch (error) {
          issue = `Description click failed: ${error.message}; re-observe before continuing`;
          snapshot = await tab.observe();
          state = await pageState(tab, videoId);
        }
      }
    }
    if (!issue && state.description_expanded) {
      let buttons = snapshot.elements.filter(e => e.role === 'button' && transcriptName.test(e.name || ''));
      if (!buttons.length) {
        // A description can render before its transcript section. Wait for that condition once.
        try {
          await tab.run(async ({page}) => {
            await page.waitForFunction(() =>
              [...document.querySelectorAll('ytd-watch-metadata button')].some(node =>
                /^(Show transcript|显示文字稿|顯示文字稿|显示转录稿|顯示轉錄稿)\s*$/i.test((node.textContent || '').trim())),
              {timeout: 8000});
          });
        } catch (error) {
          if (!/timeout|timed out|waiting failed/i.test(error.message)) issue = `Transcript entry wait failed: ${error.message}`;
        }
        snapshot = await tab.observe();
        buttons = snapshot.elements.filter(e => e.role === 'button' && transcriptName.test(e.name || ''));
      }
      if (!issue && buttons.length === 1) {
        try {
          await tab.id(buttons[0].id).click();
          await tab.waitForSelector(bodySelector, {timeout: 20000});
        } catch (error) {
          issue = `Transcript open/wait failed: ${error.message}`;
          await tab.observe();
        }
        state = await pageState(tab, videoId);
        descriptionCheck = state.segments.length ? 'captured' : 'no_body';
      } else if (!issue && !buttons.length) {
        descriptionCheck = 'no_entry';
      } else if (!issue) {
        issue = `Transcript button count: ${buttons.length}; inspect the page`;
      }
    }
  }
  if (state.segments.length) {
    let previous = -1;
    for (const segment of state.segments) {
      if (!/^\d+:\d{2}(?::\d{2})?$/.test(segment.time) || !segment.text) {
        throw new Error('A captured segment lacks a real timestamp or body; do not silently discard it');
      }
      const start = segment.time.split(':').map(Number).reduce((total, part) => total * 60 + part, 0);
      if (start < previous) throw new Error('Transcript timestamps are out of order');
      previous = start;
    }
    descriptionCheck = 'captured';
  }
  const playerCheck = descriptionCheck !== 'captured' && !issue
    ? await checkPlayer(tab, videoId, state)
    : {status: 'unverified', settings_items: [], cc_unavailable: null, issue: null};
  state = await pageState(tab, videoId);
  if (playerCheck.status !== 'unverified' && (state.playability !== 'OK' || state.ad_showing
      || state.player_video_id !== videoId || !state.media_ready)) {
    playerCheck.status = 'unverified';
    playerCheck.issue = 'Target playback changed after the settings check; captions remain unverified';
  }
  if (playerCheck.issue) issue = playerCheck.issue;
  const requests = await tab.requests();
  const targetRequests = requests.filter(request => {
    if (typeof request.url !== 'string') return false;
    const url = new URL(request.url);
    return url.pathname === '/api/timedtext' && url.searchParams.get('v') === videoId;
  });
  const captured = descriptionCheck === 'captured';
  const blocked = state.playability === 'LOGIN_REQUIRED';
  const status = captured ? 'captured' : issue || descriptionCheck === 'unverified' ? 'needs_observation'
    : blocked ? 'access_blocked'
    : playerCheck.status === 'not_offered_in_current_player' ? 'platform_captions_unavailable'
    : 'needs_player_check';
  return {
    evidence: {
      status, video_id: videoId, playability: state.playability, ad_showing: state.ad_showing,
      description_expanded: state.description_expanded,
      browser_checks: {description_transcript: descriptionCheck, target_player_captions: playerCheck.status},
      player_check: playerCheck,
      task_complete: false,
      target_timedtext_requests: targetRequests.length,
      caption_inventory_status: captured ? 'transcript_observed'
        : playerCheck.status === 'not_offered_in_current_player' ? 'not_offered_in_current_player' : 'unknown',
      expected_segments: state.segments.length,
      first_start: state.segments[0]?.time || null,
      last_start: state.segments.at(-1)?.time || null,
      duration: state.duration,
      coverage: 'not_verified',
      issue,
      next_action: captured ? 'Check transcript tail/virtualization, import the original in-memory capture, verify index, then read all pages.'
        : status === 'access_blocked' ? 'No transcript body acquired. Player captions remain unverified. Never request raw cookie values. Explicit user authorization can enable the native Safari cookie path; unchanged blocked access and rate limits must stop.'
        : status === 'platform_captions_unavailable' ? 'No captions offered in this observed player session, not proof of permanent absence. If transcription is authorized, check download access separately; do not retry a known blocked download.'
        : 'Inspect the page; if target playback works, check its subtitle menu and actual timedtext response body. Do not call this no captions.',
    },
    captured: captured ? {videoId, url: state.url, title: state.title, segments: state.segments} : null,
  };
}
