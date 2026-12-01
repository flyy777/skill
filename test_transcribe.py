from contextlib import redirect_stdout, redirect_stderr
import json
from io import BytesIO, StringIO
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
import wave

api = runpy.run_path(str(Path(__file__).with_name('transcribe')))


class TranscriptBoundaries(unittest.TestCase):
    def test_subtitle_time_carries_across_minute(self):
        with TemporaryDirectory() as directory:
            prefix = Path(directory) / 'video'
            api['export_result'](
                {'segments': [{'start': 59.9996, 'end': 61.25, 'text': '边界处的一句话'}]},
                prefix, {'id': 'p3OLlkZeDtE', 'duration': 70},
            )
            self.assertEqual(prefix.with_suffix('.vtt').read_text(),
                             'WEBVTT\n\n00:01:00.000 --> 00:01:01.250\n边界处的一句话\n')
            self.assertEqual(prefix.with_suffix('.srt').read_text(),
                             '1\n00:01:00,000 --> 00:01:01,250\n边界处的一句话\n')
            self.assertEqual(sorted(path.suffix for path in Path(directory).iterdir()), ['.srt', '.txt', '.vtt'])
            self.assertFalse(prefix.with_suffix('.json').exists())

    def test_reversed_and_nonfinite_timestamps_rejected(self):
        for start, end in ((4, 3), (float('nan'), 5), (0, float('inf')), (-1, 2)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                api['validate_segments']({'segments': [{'start': start, 'end': end, 'text': '正文'}]})

    def test_wrong_completed_video_and_language_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Wrong video'):
            api['verify_job']({'source': '0TEskYKcAcQ.m4a', 'language': 'zh'}, 'p3OLlkZeDtE', 'zh')
        with self.assertRaisesRegex(ValueError, 'language'):
            api['verify_job']({'source': 'p3OLlkZeDtE.webm', 'language': 'en'}, 'p3OLlkZeDtE', 'zh')

    def test_same_output_excludes_concurrent_workflows(self):
        with TemporaryDirectory() as directory:
            lock = Path(directory) / 'video.lock'
            with api['exclusive_run'](lock):
                with self.assertRaisesRegex(ValueError, 'already'):
                    with api['exclusive_run'](lock):
                        self.fail('Second workflow obtained the held lock')
            with api['exclusive_run'](lock):
                lock.write_text('Released lock was acquired by the next workflow')
            self.assertEqual(lock.read_text(), 'Released lock was acquired by the next workflow')

    def test_completed_results_are_reused_without_audio_or_network(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            data = {'segments': [{'start': 0, 'end': 2, 'text': '已验证的原声字幕'}]}
            api['export_result'](data, output / 'p3OLlkZeDtE', {'duration': 3})
            (output / 'p3OLlkZeDtE.job.json').write_text(json.dumps(
                {'id': 'p3OLlkZeDtE', 'language': 'zh', 'status': 'completed',
                 'source_type': 'youtube_manual'}))
            with patch.dict(api['run'].__globals__, {
                'fetch_captions': lambda *a, **k: self.fail('Completed files caused another download'),
                'submit': lambda *a, **k: self.fail('Completed files caused another transcription'),
            }):
                result = api['run']('https://youtu.be/p3OLlkZeDtE', 'zh', output, 0)
            self.assertTrue(result['reused'])
            self.assertEqual(result['provenance']['source_type'], 'youtube_manual')
            self.assertEqual((output / 'p3OLlkZeDtE.txt').read_text(),
                             '[00:00:00.000] 已验证的原声字幕\n')

    def test_missing_readable_subset_does_not_retranscribe(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            api['export_result']({'segments': [{'start': 0, 'end': 2, 'text': '正文'}]},
                                 output / 'p3OLlkZeDtE', {'duration': 3}, selected='txt')
            (output / 'p3OLlkZeDtE.job.json').write_text(json.dumps(
                {'id': 'p3OLlkZeDtE', 'language': 'zh', 'status': 'completed'}))
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                api['run']('https://youtu.be/p3OLlkZeDtE', 'zh', output, 0)

    def test_gaps_reported_without_claiming_removed_speech(self):
        with TemporaryDirectory() as directory:
            prefix = Path(directory) / 'video'
            result = api['export_result'](
                {'segments': [{'start': 0, 'end': 2, 'text': '前文'}, {'start': 30, 'end': 35, 'text': '后文'}]},
                prefix, {'duration': 40},
            )
            self.assertEqual(result['coverage']['gaps_over_15_seconds'], [{'start': 2, 'end': 30}])
            self.assertEqual(result['coverage']['tail_seconds'], 5)

    def test_default_export_never_writes_local_segment_json(self):
        with TemporaryDirectory() as directory:
            prefix = Path(directory) / 'video'
            api['export_result']({'segments': [{'start': 0, 'end': 1, 'text': '正文'}]}, prefix, {'duration': 2})
            self.assertFalse(prefix.with_suffix('.json').exists())

    def test_cleanup_refuses_unfinished_or_failed_jobs(self):
        for status in ('queued', 'running', 'failed', 'submitting'):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, 'Never remove audio'):
                api['cleanup_input']({'job_id': '1c2282babc3f4f6ea40a14bf5c19a3fc', 'status': status})


class PlatformCaptionWorkflow(unittest.TestCase):
    url = 'https://youtu.be/qNQ47TENhIc'

    def capture(self, translated=False, start_only=False):
        return {
            'video_id': 'qNQ47TENhIc', 'url': self.url, 'caption_language': 'zh-Hans',
            'source_language': 'en' if translated else 'zh', 'translated': translated,
            'automatic': None if start_only else True, 'duration': 10,
            'expected_segments': 1,
            'format': 'transcript' if start_only else 'json3',
            'data': {'segments': [{'start': 1.25, 'text': '第一行\n第二行'}]} if start_only else {
                'events': [{'tStartMs': 1250, 'dDurationMs': 2000,
                            'segs': [{'utf8': '经平台取得的正文'}]}]},
        }

    def test_default_run_stops_for_browser_instead_of_charging_for_transcription(self):
        with TemporaryDirectory() as directory, patch.dict(api['run'].__globals__, {
            'fetch_captions': lambda *a, **k: (None, {'id': 'qNQ47TENhIc', 'caption_status': 'no_matching_caption_track'}),
            'submit': lambda *a, **k: self.fail('Default run submitted audio'),
        }):
            result = api['run'](self.url, 'zh', Path(directory), 0)
            self.assertEqual(result['status'], 'needs_browser')
            state = json.loads((Path(directory) / 'qNQ47TENhIc.job.json').read_text())
            self.assertEqual(state['status'], 'needs_browser')
            self.assertNotIn('job_id', state)

    def test_access_block_does_not_retry_audio_and_browser_import_recovers(self):
        for detail in ("Sign in to confirm you’re not a bot", "HTTP Error 429: Too Many Requests"):
            with self.subTest(detail=detail), TemporaryDirectory() as directory:
                output = Path(directory)
                with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', detail)), \
                        patch.dict(api['run'].__globals__, {
                            'submit': lambda *a, **k: self.fail('Blocked access attempted an audio upload'),
                        }):
                    blocked = api['run'](self.url, None, output, 0, allow_transcription=True)
                self.assertEqual(blocked['status'], 'needs_browser')
                self.assertEqual(blocked['caption_inventory_status'], 'unknown')
                self.assertNotIn('job_id', json.loads((output / 'qNQ47TENhIc.job.json').read_text()))
                with patch.dict(api['run'].__globals__, {
                    'fetch_captions': lambda *a, **k: self.fail('Known blocked access was retried'),
                    'submit': lambda *a, **k: self.fail('Known blocked access submitted audio'),
                }):
                    retried = api['run'](self.url, None, output, 0, allow_transcription=True)
                    self.assertEqual(retried['status'], 'needs_browser')
                    api['import_captions'](self.url, output, self.capture(start_only=True))
                    recovered = api['run'](self.url, None, output, 0, allow_transcription=True)
                self.assertTrue(recovered['reused'])
                self.assertEqual(recovered['provenance']['source_type'], 'youtube_transcript_ui')
                self.assertEqual(Path(recovered['files'][0]).read_text(),
                                 '[00:00:01.250] 第一行\n第二行\n')

    def test_transcription_permission_does_not_silently_ignore_a_translation_target(self):
        with TemporaryDirectory() as directory, patch.dict(api['run'].__globals__, {
            'fetch_captions': lambda *a, **k: (None, {'id': 'qNQ47TENhIc', 'caption_status': 'no_matching_caption_track'}),
            'submit': lambda *a, **k: self.fail('Chinese transcription cannot satisfy an English subtitle request'),
        }):
            with self.assertRaisesRegex(ValueError, 'not a different subtitle target'):
                api['run'](self.url, 'zh', Path(directory), 0, allow_transcription=True, subtitle_language='en')
            self.assertNotIn('job_id', json.loads((Path(directory) / 'qNQ47TENhIc.job.json').read_text()))

    def test_translated_browser_captions_outrank_queued_audio_and_preserve_its_identity(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            state_path = output / 'qNQ47TENhIc.job.json'
            state_text = json.dumps({'id': 'qNQ47TENhIc', 'language': 'zh', 'status': 'queued',
                                     'job_id': '79941e6e995d42dbb09bb5481f0b45af'})
            state_path.write_text(state_text)
            api['import_captions'](self.url, output, self.capture(translated=True))
            with patch.dict(api['run'].__globals__, {
                'fetch_captions': lambda *a, **k: self.fail('Cached captions caused a network request'),
                'wait_for_job': lambda *a, **k: self.fail('Cached captions waited for queued audio'),
            }):
                result = api['run'](self.url, 'zh', output, 0)
            self.assertEqual(result['provenance']['source_type'], 'youtube_auto_translation')
            self.assertEqual(result['provenance']['source_caption_language'], 'en')
            self.assertEqual(state_path.read_text(), state_text)
            self.assertEqual(Path(result['files'][0]).read_text(),
                             '[00:00:01.250] 经平台取得的正文\n')

    def test_explicit_audio_resumes_the_existing_whisper_job_despite_platform_captions(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            job_id = '79941e6e995d42dbb09bb5481f0b45af'
            source = 'qNQ47TENhIc.m4a'
            (output / 'qNQ47TENhIc.job.json').write_text(json.dumps({
                'id': 'qNQ47TENhIc', 'language': 'zh', 'status': 'queued', 'job_id': job_id,
            }))
            api['import_captions'](self.url, output, self.capture(start_only=True))
            with patch.dict(api['run'].__globals__, {
                'fetch_captions': lambda *a, **k: self.fail('Direct audio requested platform metadata'),
                'submit': lambda *a, **k: self.fail('Resuming an existing job started a second download'),
                'get_job': lambda key: {'source': source, 'status': 'completed', 'language': 'zh', 'duration': 2},
                'result_parts': lambda key, kind: json.dumps({
                    'source': source, 'segments': [{'start': 0, 'end': 2, 'text': 'Whisper 正文'}],
                }),
                'cleanup_input': lambda job: {'status': 'cleaned'},
            }), redirect_stderr(StringIO()):
                result = api['run'](self.url, 'zh', output, 0, audio_only=True)
            self.assertEqual(result['provenance']['source_type'], 'modal_whisper')
            self.assertEqual(result['provenance']['job_id'], job_id)
            self.assertIn('Whisper 正文', Path(result['files'][0]).read_text())

    def test_explicit_audio_cli_stops_at_challenge_failure_without_browser_or_cloud(self):
        detail = ('WARNING: [youtube] [jsc] Error solving n challenge request using "node" provider:\n'
                  'TypeError: a.addOnDisposeCallback is not a function\n'
                  + '    at runner\n' * 300
                  + 'ERROR: Requested format is not available.')

        def download(command, **kwargs):
            self.assertIn('--no-simulate', command)
            self.assertNotIn('--dump-single-json', command)
            raise subprocess.CalledProcessError(1, command, stderr=detail)

        with TemporaryDirectory() as directory:
            output = Path(directory)
            api['import_captions'](self.url, output, self.capture(start_only=True))
            args = ['transcribe', 'run', self.url, '--audio-only', '--output-dir', directory]
            with patch.object(sys, 'argv', args), redirect_stdout(StringIO()) as stdout, \
                    patch.object(subprocess, 'run', side_effect=download) as downloader, \
                    patch.object(api['modal'].Function, 'from_name',
                                 side_effect=AssertionError('Cloud accessed before usable media')):
                self.assertEqual(api['main'](), 1)
            downloader.assert_called_once()
            receipt = json.loads(stdout.getvalue())
            self.assertEqual(receipt['error_category'], 'javascript_challenge_failed')
            self.assertEqual(receipt['stage'], 'audio_download')
            self.assertIn('a.addOnDisposeCallback is not a function', receipt['detail'])
            self.assertFalse(receipt['transcription_submitted'])
            self.assertNotIn('browser_helper', receipt)
            state = json.loads((output / 'qNQ47TENhIc.job.json').read_text())
            self.assertNotIn('job_id', state)
            self.assertFalse((output / 'qNQ47TENhIc.txt').exists())

    def test_start_only_browser_capture_preserves_unknown_ends_and_multiline_text(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            imported = api['import_captions'](self.url, output, self.capture(start_only=True))
            self.assertEqual(imported['coverage']['last_start'], 1.25)
            self.assertIsNone(imported['coverage']['last_end'])
            self.assertIsNone(imported['coverage']['tail_seconds'])
            self.assertFalse((output / 'qNQ47TENhIc.platform.zh-Hans.vtt').exists())
            self.assertFalse((output / 'qNQ47TENhIc.platform.zh-Hans.srt').exists())
            result = api['run'](self.url, 'zh', output, 0)
            self.assertEqual(result['segments'], 1)
            self.assertEqual(Path(result['files'][0]).read_text(), '[00:00:01.250] 第一行\n第二行\n')

    def test_truncated_handoff_cannot_overwrite_saved_captions(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            saved = api['import_captions'](self.url, output, self.capture())
            paths = [Path(path) for path in saved['files']] + [Path(saved['source_record'])]
            before = {path: path.read_bytes() for path in paths}
            for start_only in (False, True):
                with self.subTest(start_only=start_only):
                    capture = self.capture(start_only=start_only)
                    capture['expected_segments'] = 324
                    capture['duration'] = 400
                    capture['data'] = {'segments': [
                        {'start': i, 'text': f'第{i}段'} for i in range(100)
                    ]} if start_only else {'events': [
                        {'tStartMs': i * 1000, 'dDurationMs': 1000,
                         'segs': [{'utf8': f'第{i}段'}]} for i in range(100)
                    ]}
                    with self.assertRaisesRegex(ValueError, 'expected 324, received 100'):
                        api['import_captions'](self.url, output, capture)
                    self.assertEqual({path: path.read_bytes() for path in paths}, before)

    def test_missing_or_invalid_capture_count_creates_no_archive(self):
        for expected in (None, True, 0, -1, 1.0, '1'):
            with self.subTest(expected=expected), TemporaryDirectory() as directory:
                output = Path(directory) / 'new-archive'
                capture = self.capture()
                if expected is None:
                    del capture['expected_segments']
                else:
                    capture['expected_segments'] = expected
                with self.assertRaisesRegex(ValueError, 'expected_segments'):
                    api['import_captions'](self.url, output, capture)
                self.assertFalse(output.exists())

    def test_json3_count_ignores_window_and_blank_events(self):
        with TemporaryDirectory() as directory:
            capture = self.capture()
            capture['data']['events'] = [
                {'tStartMs': 0, 'wWinId': 1},
                {'tStartMs': 0, 'segs': [{'utf8': '\n'}]},
                *capture['data']['events'],
            ]
            result = api['import_captions'](self.url, Path(directory), capture)
            self.assertEqual(Path(result['files'][0]).read_text(),
                             '[00:00:01.250] 经平台取得的正文\n')


    def test_wrong_video_import_cannot_replace_verified_captions(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            result = api['import_captions'](self.url, output, self.capture())
            before = Path(result['files'][0]).read_text()
            capture = self.capture()
            capture['video_id'] = 'p3OLlkZeDtE'
            with self.assertRaisesRegex(ValueError, 'different video'):
                api['import_captions'](self.url, output, capture)
            self.assertEqual(Path(result['files'][0]).read_text(), before)

    def test_translation_cannot_overwrite_original_caption_text(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            result = api['import_captions'](self.url, output, self.capture())
            before = Path(result['files'][0]).read_text()
            with self.assertRaisesRegex(ValueError, 'overwrite source-language'):
                api['import_captions'](self.url, output, self.capture(translated=True))
            self.assertEqual(Path(result['files'][0]).read_text(), before)

    def test_original_only_does_not_reuse_translations(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            api['import_captions'](self.url, output, self.capture(translated=True))
            with patch.dict(api['run'].__globals__, {
                'fetch_captions': lambda *a, **k: (None, {'id': 'qNQ47TENhIc', 'caption_status': 'no_matching_caption_track'}),
                'submit': lambda *a, **k: self.fail('Original-only preference submitted audio'),
            }):
                result = api['run'](self.url, 'zh', output, 0, original_only=True)
            self.assertEqual(result['status'], 'needs_browser')

    def test_native_caption_is_preferred_to_translation_and_signed_urls_stay_out_of_provenance(self):
        info = {
            'id': 'qNQ47TENhIc', 'duration': 10,
            'subtitles': {'zh-Hans': [{'ext': 'json3', 'url': 'https://example.invalid/caption?lang=en&tlang=zh-Hans&sig=secret'}]},
            'automatic_captions': {'zh': [{'ext': 'json3', 'url': 'https://example.invalid/caption?lang=zh&kind=asr&sig=secret'}]},
        }
        def response(request, **kwargs):
            native = 'lang=zh&' in request.full_url
            return BytesIO(json.dumps({'events': [{'tStartMs': 0, 'dDurationMs': 1000,
                                                  'segs': [{'utf8': '中文原声' if native else '翻译文字'}]}]}).encode())
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, json.dumps(info), '')), \
                patch.dict(api['fetch_captions'].__globals__, {'urlopen': response}):
            data, provenance = api['fetch_captions'](self.url, 'qNQ47TENhIc', 'zh')
        self.assertEqual(data['segments'][0]['text'], '中文原声')
        self.assertEqual(provenance['source_type'], 'youtube_auto')
        self.assertFalse(provenance['translated'])
        self.assertNotIn('secret', json.dumps(provenance))

    def test_asr_in_subtitles_is_not_mislabeled_as_manual_in_either_language(self):
        for language in ('zh-CN', 'en'):
            with self.subTest(language=language), TemporaryDirectory() as directory:
                info = {'id': 'qNQ47TENhIc', 'duration': 10, 'subtitles': {
                    language: [{'ext': 'json3', 'url': f'https://example.invalid/caption?lang={language}&caps=asr'}],
                }}
                body = json.dumps({'events': [{'tStartMs': 0, 'dDurationMs': 1000,
                                               'segs': [{'utf8': '平台识别正文'}]}]}).encode()
                with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, json.dumps(info), '')), \
                        patch.dict(api['fetch_captions'].__globals__, {'urlopen': lambda *a, **k: BytesIO(body)}):
                    data, provenance = api['fetch_captions'](self.url, 'qNQ47TENhIc', language)
                result = api['save_platform_captions'](data, Path(directory), {**provenance, 'url': self.url})
                manifest = json.loads(Path(result['source_record']).read_text())
                self.assertEqual(manifest['tracks'][0]['source_type'], 'youtube_auto')
                self.assertIs(manifest['tracks'][0]['automatic'], True)
                self.assertEqual(manifest['tracks'][0]['source_caption_language'], language)
                self.assertFalse(manifest['tracks'][0]['translated'])

    def test_rate_limit_stops_before_another_track_or_audio_submission(self):
        info = {'id': 'qNQ47TENhIc', 'subtitles': {
            'en': [{'ext': 'json3', 'url': 'https://example.invalid/caption?lang=en'}],
            'en-US': [{'ext': 'json3', 'url': 'https://example.invalid/caption?lang=en-US'}],
        }}
        download = Mock(side_effect=HTTPError('https://example.invalid/caption', 429, 'Too Many Requests', {}, None))
        with TemporaryDirectory() as directory, \
                patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, json.dumps(info), '')), \
                patch.dict(api['fetch_captions'].__globals__, {
                    'submit': lambda *a, **k: self.fail('Rate-limited default run submitted audio'),
                    'urlopen': download,
                }):
            result = api['run'](self.url, 'en', Path(directory), 0)
            self.assertEqual(result['status'], 'needs_browser')
            self.assertEqual(result['caption_status'], 'rate_limited')
            self.assertEqual(download.call_count, 1)
            state = json.loads((Path(directory) / 'qNQ47TENhIc.job.json').read_text())
            self.assertNotIn('job_id', state)

    def test_translation_is_available_but_never_mislabeled_as_original(self):
        info = {'id': 'qNQ47TENhIc', 'duration': 10, 'automatic_captions': {
            'en-orig': [{'ext': 'json3', 'url': 'https://example.invalid/caption?lang=en&kind=asr'}],
            'zh-Hans': [{'ext': 'json3', 'url': 'https://example.invalid/caption?lang=en&tlang=zh-Hans&kind=asr'}],
        }}
        body = json.dumps({'events': [{'tStartMs': 0, 'dDurationMs': 1000, 'segs': [{'utf8': '翻译稿'}]}]}).encode()
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, json.dumps(info), '')), \
                patch.dict(api['fetch_captions'].__globals__, {'urlopen': lambda *a, **k: BytesIO(body)}):
            data, provenance = api['fetch_captions'](self.url, 'qNQ47TENhIc', 'zh')
            original, inventory = api['fetch_captions'](self.url, 'qNQ47TENhIc', 'zh', original_only=True)
        self.assertEqual(data['segments'][0]['text'], '翻译稿')
        self.assertEqual(provenance['source_type'], 'youtube_auto_translation')
        self.assertEqual(provenance['source_caption_language'], 'en')
        self.assertIsNone(original)
        self.assertEqual(inventory['caption_status'], 'no_matching_caption_track')
        self.assertEqual(inventory['available_caption_languages'], ['en', 'zh-Hans'])

    def test_empty_http_success_is_not_a_subtitle(self):
        info = {'id': 'qNQ47TENhIc', 'automatic_captions': {
            'zh': [{'ext': 'json3', 'url': 'https://example.invalid/caption?lang=zh&kind=asr'}],
        }}
        for body in (b'', b'{}', b'[]', b'{"events":[]}', b'{"events":[null]}'):
            with self.subTest(body=body), \
                    patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, json.dumps(info), '')), \
                    patch.dict(api['fetch_captions'].__globals__, {'urlopen': lambda *a, **k: BytesIO(body)}):
                data, provenance = api['fetch_captions'](self.url, 'qNQ47TENhIc', 'zh')
            self.assertIsNone(data)
            self.assertEqual(provenance['caption_status'], 'invalid_content')


class AuthorizedSafariCookies(unittest.TestCase):
    url = PlatformCaptionWorkflow.url
    identity = "qNQ47TENhIc"

    def test_new_authorization_can_retry_anonymous_auth_failure_but_not_loop(self):
        failure = subprocess.CompletedProcess([], 1, "", "Sign in to confirm you're not a bot")
        with TemporaryDirectory() as directory:
            output = Path(directory)
            with patch.object(subprocess, "run", side_effect=[failure, failure]):
                api["run"](self.url, None, output, 0, allow_transcription=True)
                authorized = api["run"](self.url, None, output, 0, allow_transcription=True,
                                        cookies_from_browser="safari")
            self.assertEqual(authorized["access_status"], "authentication_required")
            self.assertEqual(authorized["cookies_from_browser"], "safari")
            with patch.object(subprocess, "run", side_effect=AssertionError("Repeated blocked access")):
                unchanged = api["run"](self.url, None, output, 0, allow_transcription=True,
                                       cookies_from_browser="safari")
            self.assertIsNone(unchanged["existing_job_id"])
            state = json.loads((output / f"{self.identity}.job.json").read_text())
            self.assertNotIn("job_id", state)

    def test_cookie_authorization_never_bypasses_rate_limit(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            (output / f"{self.identity}.job.json").write_text(json.dumps({
                "id": self.identity, "access_status": "rate_limited", "status": "needs_browser",
            }))
            with patch.object(subprocess, "run", side_effect=AssertionError("Retried rate-limited access")):
                result = api["run"](self.url, None, output, 0, allow_transcription=True,
                                    cookies_from_browser="safari")
            self.assertEqual(result["access_status"], "rate_limited")
            self.assertIsNone(result["existing_job_id"])

    def test_safari_store_denial_stops_before_audio_upload_and_is_not_retried(self):
        failure = subprocess.CompletedProcess([], 1, "", "Could not read Safari cookies: Operation not permitted")
        with TemporaryDirectory() as directory:
            output = Path(directory)
            with patch.object(subprocess, "run", return_value=failure):
                result = api["run"](self.url, None, output, 0, allow_transcription=True,
                                    cookies_from_browser="safari")
            self.assertEqual(result["access_status"], "cookies_unavailable")
            with patch.object(subprocess, "run", side_effect=AssertionError("Retried denied Safari store")):
                api["run"](self.url, None, output, 0, allow_transcription=True, cookies_from_browser="safari")
            self.assertNotIn("job_id", json.loads((output / f"{self.identity}.job.json").read_text()))

    def test_cookie_authorization_alone_does_not_authorize_paid_transcription(self):
        info = {"id": self.identity, "title": "Authorized page without captions"}
        with TemporaryDirectory() as directory, \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(info), "")):
            result = api["run"](self.url, None, Path(directory), 0, cookies_from_browser="safari")
            self.assertEqual(result["status"], "needs_browser")
            self.assertIsNone(result["existing_job_id"])
            self.assertEqual(result["caption_status"], "no_caption_tracks")

    def test_empty_audio_failure_is_reported_without_cookie_permission_claim_or_cloud_job(self):
        metadata = subprocess.CompletedProcess([], 0, json.dumps({
            "id": self.identity, "duration": 6303,
        }), "")
        failure = subprocess.CalledProcessError(
            1, ["yt-dlp"], stderr="ERROR: The downloaded file is empty")
        with TemporaryDirectory() as directory:
            output = Path(directory)
            (output / f"{self.identity}.job.json").write_text(json.dumps({
                "id": self.identity, "language": None, "detail": "Old Safari permission error",
                "caption_inventory_status": "unknown",
            }))
            with patch.object(subprocess, "run", side_effect=[metadata, failure]), \
                    patch.object(api["modal"].Function, "from_name",
                                 side_effect=AssertionError("Cloud accessed before usable media")):
                result = api["run"](self.url, None, output, 0, allow_transcription=True,
                                    cookies_from_browser="safari")
            self.assertEqual(result["status"], "download_failed")
            self.assertEqual(result["error_category"], "empty_media")
            self.assertFalse(result["transcription_submitted"])
            state = json.loads((output / f"{self.identity}.job.json").read_text())
            self.assertNotIn("job_id", state)
            self.assertNotIn("detail", state)
            self.assertNotIn("caption_inventory_status", state)
            self.assertEqual(state["download_failure"]["error_category"], "empty_media")

    def test_audio_download_error_categories_use_current_diagnostic(self):
        cases = [
            ("ERROR: The downloaded file is empty", "empty_media"),
            ("Sign in to confirm you're not a bot. Use --cookies-from-browser", "authentication_required"),
            ("HTTP Error 429: Too Many Requests; Safari cookies enabled", "rate_limited"),
            ("Could not read Safari cookies: Operation not permitted", "cookies_unavailable"),
            ("Safari Cookies.binarycookies: Permission denied", "cookies_unavailable"),
            ("HTTP Error 403: Forbidden; --cookies-from-browser safari", "media_download_failed"),
            ("Permission denied writing output audio", "media_download_failed"),
        ]
        for detail, category in cases:
            with self.subTest(detail=detail), TemporaryDirectory() as directory, \
                    patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(
                        1, ["yt-dlp"], stderr=detail)):
                with self.assertRaises(api["MediaDownloadError"]) as caught:
                    api["get_source"](self.url, Path(directory), "safari")
                self.assertEqual(caught.exception.receipt["error_category"], category)

    def test_success_exit_with_zero_byte_media_never_reaches_transcription(self):
        with TemporaryDirectory() as directory:
            audio = Path(directory) / f"{self.identity}.m4a"
            audio.touch()
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 0, str(audio) + "\n", "")):
                with self.assertRaises(api["MediaDownloadError"]) as caught:
                    api["get_source"](self.url, Path(directory), "safari")
            self.assertEqual(caught.exception.receipt["error_category"], "empty_media")

    def test_download_never_overwrites_existing_user_audio(self):
        def source(_url, work_dir, _browser):
            path = work_dir / f"{self.identity}.wav"
            with wave.open(str(path), "wb") as wav:
                wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                wav.writeframes(b"\x00\x00" * 800)
            return path

        with TemporaryDirectory() as directory:
            output = Path(directory)
            existing = output / f"{self.identity}.wav"
            existing.write_bytes(b"existing user audio")
            with patch.dict(api["download_audio"].__globals__, {"get_source": source}):
                with self.assertRaises(FileExistsError):
                    api["download_audio"](self.url, output, "safari")
            self.assertEqual(existing.read_bytes(), b"existing user audio")
            self.assertEqual(list(output.glob(f".{self.identity}-*")), [])



    def test_subdown_auto_fallback_switches_to_whisper_on_caption_429(self):
        info = {"id": self.identity, "duration": 10, "subtitles": {
            "zh": [{"ext": "json3", "url": "https://example.invalid/caption?lang=zh"}],
        }}
        download = Mock(side_effect=HTTPError("https://example.invalid/caption", 429, "Too Many Requests", {}, None))
        job_id = "79941e6e995d42dbb09bb5481f0b45af"
        source = f"{self.identity}.m4a"
        with TemporaryDirectory() as directory, \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(info), "")), \
                patch.dict(api["fetch_captions"].__globals__, {"urlopen": download}), \
                patch.dict(api["run"].__globals__, {
                    "submit": lambda *a, **k: {"job_id": job_id, "call_id": "fc-1", "status": "queued"},
                    "get_job": lambda key: {"source": source, "status": "completed", "language": "zh", "duration": 10},
                    "result_parts": lambda key, kind: json.dumps({
                        "source": source, "segments": [{"start": 0, "end": 2, "text": "SubDown 429 自动降级 Whisper"}],
                    }),
                    "cleanup_input": lambda job: {"status": "cleaned"},
                }), redirect_stderr(StringIO()):
            result = api["run"](self.url, "zh", Path(directory), 0, auto_fallback=True)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["provenance"]["source_type"], "modal_whisper")

    def test_anonymous_downloader_options_include_subdown_android_web_client(self):
        opts = api["downloader_options"](None)
        self.assertIn("--extractor-args", opts)
        self.assertIn("youtube:player_client=android,web", opts)
        safari_opts = api["downloader_options"]("safari")
        self.assertIn("--cookies-from-browser", safari_opts)
        self.assertNotIn("youtube:player_client=android,web", safari_opts)


class IndexedCaptionCompletion(unittest.TestCase):
    url = PlatformCaptionWorkflow.url
    capture = PlatformCaptionWorkflow.capture

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.archive = root / '字幕存档'
        self.archive.mkdir()
        self.indexer = root / '字幕知识库' / 'kb'
        self.indexer.parent.mkdir()
        shutil.copy2(api['SUBTITLE_INDEXER'], self.indexer)
        self.indexer.with_name('metadata.csv').write_text('source,published,title,channel,url\n')
        self.settings = patch.dict(api['main'].__globals__, {
            'SUBTITLE_ARCHIVE': self.archive, 'SUBTITLE_INDEXER': self.indexer,
        })
        self.settings.start()
        self.addCleanup(self.settings.stop)
        self.result = api['import_captions'](self.url, self.archive, self.capture())

    def run_cached_cli(self):
        stdout, stderr = StringIO(), StringIO()
        with patch.object(sys, 'argv', ['transcribe', 'run', self.url, '--language', 'zh']), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            code = api['main']()
        return code, json.loads(stdout.getvalue())

    def test_completion_includes_retrievable_correct_video_and_language(self):
        code, result = self.run_cached_cli()
        self.assertEqual(code, 0)
        self.assertEqual(result['status'], 'completed')
        evidence = result['index']['evidence']
        self.assertEqual(evidence['video_id'], 'qNQ47TENhIc')
        self.assertEqual(evidence['language'], 'zh-Hans')
        self.assertEqual(evidence['source_type'], 'youtube_auto')
        self.assertEqual(evidence['file'], 'qNQ47TENhIc.platform.zh-Hans.srt')
        self.assertEqual(evidence['start'], '00:00:01.250')
        self.assertEqual(evidence['url'], self.url + '?t=1')
        context = subprocess.run([str(self.indexer), 'context', str(evidence['id'])],
                                 capture_output=True, text=True, check=True)
        self.assertIn('经平台取得的正文', json.loads(context.stdout)[0]['excerpt'])

    def test_detected_whisper_language_survives_archive_indexing(self):
        identity = 'xms3J-n2Vis'
        provenance = {'id': identity, 'language': None, 'detected_language': 'zh',
                      'status': 'completed', 'source_type': 'modal_whisper',
                      'url': f'https://youtu.be/{identity}', 'duration': 2}
        api['save_json'](self.archive / f'{identity}.job.json', provenance)
        result = api['export_result'](
            {'segments': [{'start': 0, 'end': 1, 'text': '自动识别语言的原声转录'}]},
            self.archive / identity, provenance)
        receipt = api['index_archived_captions'](result['files'][0])
        self.assertEqual(receipt['status'], 'verified')
        self.assertEqual(receipt['evidence']['language'], 'zh')
        self.assertEqual(receipt['evidence']['source_type'], 'modal_whisper')
        self.assertEqual(receipt['evidence']['video_id'], identity)

    def test_index_failure_is_not_completed_and_preserves_saved_captions(self):
        self.indexer.unlink()
        code, result = self.run_cached_cli()
        self.assertEqual(code, 4)
        self.assertEqual(result['status'], 'saved_not_indexed')
        self.assertEqual(result['index']['status'], 'failed')
        self.assertEqual(Path(result['files'][0]).read_text(),
                         '[00:00:01.250] 经平台取得的正文\n')

    def test_stale_subtitle_cannot_pass_verification(self):
        self.run_cached_cli()
        path = Path(self.result['files'][0])
        path.write_text('[00:00:01.250] 已修改但尚未重新索引的正文\n')
        checked = subprocess.run([str(self.indexer), 'verify', path.name],
                                 capture_output=True, text=True)
        self.assertNotEqual(checked.returncode, 0)
        self.assertIn('请先运行 kb index', checked.stderr)


if __name__ == '__main__':
    unittest.main()
