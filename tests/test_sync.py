"""LRC parsing, title cleanup, lrclib fallback/cache and anchor jitter filtering."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import reisync_core as core


class ParseLrcTests(unittest.TestCase):
    def test_multiple_stamps_and_sorting(self):
        lines = core.parse_lrc("[00:45.00]b\n[00:12.00][00:30.50]chorus\n")
        self.assertEqual(lines, [(12.0, 'chorus'), (30.5, 'chorus'), (45.0, 'b')])

    def test_stamp_without_fraction_and_colon_fraction(self):
        lines = core.parse_lrc("[01:05]x\n[00:02:50]y")
        self.assertEqual(lines, [(2.5, 'y'), (65.0, 'x')])

    def test_offset_tag_shifts_earlier(self):
        lines = core.parse_lrc("[offset:+500]\n[00:10.00]x")
        self.assertEqual(lines, [(9.5, 'x')])

    def test_metadata_lines_ignored(self):
        self.assertEqual(core.parse_lrc("[ar:Someone]\n[ti:Song]"), [])


class CleanTitleTests(unittest.TestCase):
    def test_cleanup(self):
        self.assertEqual(core.clean_title('Song - Remastered 2011'), 'Song')
        self.assertEqual(core.clean_title('Song (feat. X)'), 'Song')
        self.assertEqual(core.clean_title('Song [Live]'), 'Song')
        self.assertEqual(core.clean_title('Plain Song'), 'Plain Song')


class FetchLyricsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = patch.object(core, 'LYRICS_CACHE_DIR', self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_search_fallback_then_cache(self):
        calls = []

        def fake(endpoint, params):
            calls.append((endpoint, params['track_name']))
            if endpoint == 'search':
                return [
                    {'duration': 300, 'syncedLyrics': '[00:01.00]far'},
                    {'duration': 201, 'plainLyrics': 'plain'},
                    {'duration': 199, 'syncedLyrics': '[00:01.00]near'},
                ]
            return None

        with patch.object(core, '_lrclib', side_effect=fake):
            data = core.fetch_lyrics('A', 'Song - Remastered', 200)
        self.assertEqual(data['syncedLyrics'], '[00:01.00]near')
        self.assertEqual(calls, [('get', 'Song - Remastered'), ('get', 'Song'), ('search', 'Song')])

        with patch.object(core, '_lrclib', side_effect=AssertionError('no network on cache hit')):
            self.assertEqual(core.fetch_lyrics('A', 'Song - Remastered', 200), data)

    def test_not_found_not_cached(self):
        with patch.object(core, '_lrclib', return_value=None):
            self.assertIsNone(core.fetch_lyrics('A', 'B', 100))
        self.assertEqual(os.listdir(self.tmp.name), [])


class AnchorTests(unittest.TestCase):
    def test_small_drift_ignored_big_applied(self):
        a = core.PositionAnchor(10.0, 100.0, True)
        a.update(12.1, 102.0, True)          # expected 12.0, diff 0.1 -> ignored
        self.assertEqual((a._position, a._timestamp), (10.0, 100.0))
        a.update(13.0, 102.0, True)          # diff 1.0 -> seek, applied
        self.assertEqual((a._position, a._timestamp), (13.0, 102.0))

    def test_pause_always_applied(self):
        a = core.PositionAnchor(10.0, 100.0, True)
        a.update(10.05, 100.0, False)
        self.assertFalse(a._playing)
        self.assertEqual(a.estimate_now(), 10.05)


if __name__ == '__main__':
    unittest.main()
