"""Glitch boundaries, audio response and isolation from the rest of the frame."""
import ctypes
import importlib
import importlib.util
from pathlib import Path
import random
import re
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from corrupted import (
    BASS_COLORS, CONSOLE_NOISE, TREBLE_COLORS, CorruptedEffect, PROFILES, _cells, _row,
)


ANSI = re.compile(r'\x1b\[[0-9;]*m')


class CorruptedTests(unittest.TestCase):
    def test_idle_and_paused_frames_remain_exact(self):
        effect = CorruptedEffect(rng=random.Random(3))
        rows = ['\x1b[31mSUBTITLE\x1b[0m']
        self.assertIs(effect.apply(rows, 20, 0), rows)
        effect.update(0, 0, [0] * 24, True)
        effect.update(0.05, 1, [1] * 24, True)
        self.assertGreater(effect.amount, 0)
        effect.update(0.1, 1, [1] * 24, False)
        self.assertIs(effect.apply(rows, 20, 0.1), rows)

    def test_bass_and_treble_transients_trigger_and_decay(self):
        class NoChaosRandom(random.Random):
            def random(self):
                return 0.99
        for band in (0, 23):
            effect = CorruptedEffect(rng=NoChaosRandom(2))
            effect.update(1, 0, [0.2] * 24, True)
            hit = [0.2] * 24
            hit[band] = 1
            effect.update(1.05, 0, hit, True)
            self.assertGreater(effect.amount, 0)
            self.assertTrue(effect.on_beat)
            self.assertEqual(effect.colors, BASS_COLORS if band == 0 else TREBLE_COLORS)
            effect.update(3, 0, hit, True)
            self.assertEqual(effect.amount, 0)

    def test_chaos_can_trigger_without_audio_changes(self):
        class ChaosRandom(random.Random):
            def random(self):
                return 0.0
        effect = CorruptedEffect(rng=ChaosRandom(5))
        effect.update(0, 0.2, [0.2] * 24, False)
        effect.update(0.05, 0.2, [0.2] * 24, True)
        self.assertGreater(effect.amount, 0)
        self.assertFalse(effect.on_beat)
        rows = ['    SUBTITLE    ']
        self.assertIs(effect.lyric_margins(rows, rows, 16, 0.05), rows)

    def test_chaos_respects_silence_and_does_not_replace_a_hit(self):
        class ChaosRandom(random.Random):
            def random(self):
                return 0.0

        effect = CorruptedEffect('heavy', ChaosRandom(8))
        silent = [0.0] * 24
        effect.update(0, 0, silent, True)
        effect.update(0.05, 0, silent, True)
        self.assertEqual(effect.amount, 0)
        effect.update(0.10, 0.95, [1.0] + silent[1:], True)
        burst = effect.peak, effect.seed, effect.until
        effect.update(0.15, 0.2, silent, True)
        self.assertTrue(effect.on_beat)
        self.assertEqual((effect.peak, effect.seed, effect.until), burst)

    def test_margin_noise_keeps_unrevealed_columns_and_colors_intact(self):
        effect = CorruptedEffect('heavy', random.Random(4))
        effect.update(0, 0, [0] * 24, True)
        effect.update(0.05, 1, [1] * 24, True)
        width = 40
        full_row = (' ' * 10 + 'READ THIS TEXT').ljust(width)
        partial = full_row[:14].ljust(width)
        rows = ['\x1b[32m' + partial + '\x1b[0m']
        changed = effect.lyric_margins(rows, [full_row], width, 0.05)
        self.assertNotEqual(changed, rows)
        before, after = _cells(rows[0], width), _cells(changed[0], width)
        self.assertEqual(after[8:26], before[8:26])
        self.assertEqual(len(ANSI.sub('', changed[0])), width)
        self.assertTrue(all(new[0] in CONSOLE_NOISE for old, new in zip(before, after) if old != new))
        tight = ['READ THIS']
        self.assertIs(effect.lyric_margins(tight, tight, len(tight[0]), 0.05), tight)

    def test_all_strengths_keep_ansi_and_rows_inside_columns(self):
        for strength in PROFILES:
            for width in (1, 6, 30, 100):
                rows = [('\x1b[38;5;77m⣿⣷⢿⣤ABCDEF' * 12) + '\x1b[0m'] * 16
                original = list(rows)
                effect = CorruptedEffect(strength)
                effect.amount = 1
                for tick in range(12):
                    distorted = effect.apply(rows, width, tick / 14)
                    self.assertEqual(len(distorted), len(rows))
                    for old, row in zip(rows, distorted):
                        plain = ANSI.sub('', row)
                        self.assertNotIn('\x1b', plain)
                        if row != old:
                            self.assertEqual(len(plain), width)
                            self.assertTrue(row.endswith('\x1b[0m'))
                self.assertEqual(rows, original)

    def test_cell_slicing_retains_original_color(self):
        row = '\x1b[31mAB\x1b[32mCD\x1b[0m'
        cells = _cells(row, 4)
        self.assertEqual(cells[2], ('C', '\x1b[32m'))
        self.assertEqual(ANSI.sub('', _row(cells[2:])), 'CD')


class FrameIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / 'lyrics_console.py'
        spec = importlib.util.spec_from_file_location('_test_lyrics_console', path)
        cls.console = importlib.util.module_from_spec(spec)
        # Import the real renderer without a window, installed fonts or live streams.
        with patch.dict(sys.modules, {'pyfiglet': types.SimpleNamespace(Figlet=MagicMock())}), \
             patch.object(ctypes, 'windll', MagicMock(), create=True), \
             patch.object(sys, 'stdin', MagicMock()), \
             patch.object(sys, 'stdout', MagicMock()), \
             patch.object(sys, 'argv', ['lyrics_console.py']):
            spec.loader.exec_module(cls.console)

    def test_corruption_changes_only_character_and_subtitles(self):
        c = self.console
        snap = c.State().snapshot()
        snap.update(artist='ARTIST', title='TITLE', lyric='CURRENT',
                    prev_lyric='PREVIOUS', next_lyric='NEXT', lyric_since=0,
                    level=0.8, bands=[0.8] * 24, playing=True)
        caches = {name: types.SimpleNamespace(get=lambda text, width: [text])
                  for name in ('title_big', 'title_small', 'lyric')}
        effect = CorruptedEffect('heavy', random.Random(2))
        effect.update(9.95, 0, [0] * 24, True)
        with patch.object(c, 'term_size', return_value=(160, 55)):
            normal = c.compose_frame(snap, caches, snap['bands'], 10).split('\n')
            changed = c.compose_frame(snap, caches, snap['bands'], 10, effect).split('\n')
        self.assertEqual(len(normal), len(changed))
        self.assertEqual(normal[:5], changed[:5])
        self.assertEqual(normal[-4:], changed[-4:])
        left_w = max(160 - c.CHAR_WIDTH - 4, 30)
        normal_plain = [c.ANSI_RE.sub('', row) for row in normal]
        changed_plain = [c.ANSI_RE.sub('', row) for row in changed]
        current = next(i for i, row in enumerate(normal_plain) if 'CURRENT' in row)
        self.assertNotEqual(normal_plain[current][:left_w], changed_plain[current][:left_w])
        start = normal_plain[current].index('CURRENT')
        changed_cells = _cells(changed[current].removesuffix(c.CLEAR_EOL), left_w)
        self.assertEqual(changed_cells[start:start + 7], [(ch, c.LYRIC_C) for ch in 'CURRENT'])
        for i, (before, after) in enumerate(zip(normal_plain, changed_plain)):
            if i != current:
                self.assertEqual(before[:left_w], after[:left_w])
        self.assertNotEqual([row[left_w:] for row in normal_plain],
                            [row[left_w:] for row in changed_plain])
        caption = next(i for i, row in enumerate(normal) if c.CHAR_CAPTION in row)
        self.assertEqual(normal[caption].split(c.ACCENT2)[-1],
                         changed[caption].split(c.ACCENT2)[-1])
        # Spectrum mode leaves every cell left of the character alone.
        snap.update(lyric='', prev_lyric='', next_lyric='')
        with patch.object(c, 'term_size', return_value=(160, 55)):
            normal = c.compose_frame(snap, caches, snap['bands'], 10).split('\n')
            changed = c.compose_frame(snap, caches, snap['bands'], 10, effect).split('\n')
        for before, after in zip(normal, changed):
            self.assertEqual(ANSI.sub('', before)[:left_w], ANSI.sub('', after)[:left_w])

    def test_paused_corrupted_frame_matches_original_exactly(self):
        c = self.console
        snap = c.State().snapshot()
        snap.update(lyric='TEXT', prev_lyric='BEFORE', next_lyric='AFTER')
        caches = {name: types.SimpleNamespace(get=lambda text, width: [text])
                  for name in ('title_big', 'title_small', 'lyric')}
        with patch.object(c, 'term_size', return_value=(160, 55)):
            original = c.compose_frame(snap, caches, snap['bands'], 10)
            paused = c.compose_frame(snap, caches, snap['bands'], 10, CorruptedEffect())
        self.assertEqual(original, paused)

    def test_core_passes_strength_alongside_theme_and_swap(self):
        dependencies = {name: MagicMock() for name in
                        ('numpy', 'pyaudiowpatch', 'requests', 'spotipy', 'spotipy.oauth2')}
        with patch.dict(sys.modules, dependencies):
            core = importlib.import_module('reisync_core')
            try:
                with patch.object(core.subprocess, 'Popen') as launch, \
                     patch.object(core.subprocess, 'CREATE_NEW_CONSOLE', 0, create=True), \
                     patch.object(core, 'CORRUPTED', True), \
                     patch.object(core, 'SWAP_ACCENT', True), \
                     patch.object(core, 'CORRUPTED_STRENGTH', 'heavy'):
                    core.DisplayConsole()
                    args = launch.call_args.args[0]
                    self.assertIn('--theme', args)
                    self.assertIn('--swap-accent', args)
                    self.assertEqual(args[-3:], ['--corrupted', '--corrupted-strength', 'heavy'])
                with patch.object(core.subprocess, 'Popen') as launch, \
                     patch.object(core.subprocess, 'CREATE_NEW_CONSOLE', 0, create=True), \
                     patch.object(core, 'CORRUPTED', False):
                    core.DisplayConsole()
                    self.assertNotIn('--corrupted', launch.call_args.args[0])
            finally:
                sys.modules.pop('reisync_core', None)

    def test_lost_playback_stops_corruption_input(self):
        dependencies = {name: MagicMock() for name in
                        ('numpy', 'pyaudiowpatch', 'requests', 'spotipy', 'spotipy.oauth2')}
        playback = dict(artist='Artist', title='Title', position_sec=1, duration_sec=30,
                        is_playing=True, at=100, track_id='track')
        display = MagicMock()
        with patch.dict(sys.modules, dependencies):
            app = importlib.import_module('main')
            with patch.object(app, 'get_spotify_client'), \
                 patch.object(app, 'fetch_lyrics', return_value=None), \
                 patch.object(app, 'log_history'), \
                 patch.object(app, 'get_playback', side_effect=[playback, None]), \
                 patch.object(app.time, 'sleep'), \
                 patch.object(app.time, 'monotonic', return_value=104), \
                 patch('builtins.print'), self.assertRaises(StopIteration):
                app._main_loop(display)
        self.assertEqual([call.args for call in display.pos.call_args_list],
                         [(1, 30, True), (5, 30, False)])


if __name__ == '__main__':
    unittest.main()


class LookalikeTests(unittest.TestCase):
    def test_lookalike_keeps_family_and_braille_shape(self):
        from corrupted import lookalike, LOOKALIKE
        rng = random.Random(1)
        for _ in range(200):
            self.assertIn(lookalike('█', rng), LOOKALIKE['█'])
            b = lookalike('⣿', rng)
            self.assertTrue('⠁' <= b <= '⣿')
            self.assertLessEqual(bin((ord(b) - 0x2800) ^ 0xFF).count('1'), 2)
        self.assertEqual(lookalike('?', rng), '?')

    def test_lyric_decay_keeps_width_and_blanks(self):
        effect = CorruptedEffect('heavy', random.Random(3))
        effect.amount = 1
        effect.seed = 5
        rows = ['\x1b[32m' + '  ██▀▀▄▄  ' * 4 + '\x1b[0m'] * 4
        for tick in range(20):
            out = effect.lyric_decay(rows, 40, tick / 14)
            for old, new in zip(rows, out):
                before, after = _cells(old, 40), _cells(new, 40)
                self.assertEqual(len(ANSI.sub('', new)), 40)
                self.assertTrue(all((o[0] == ' ') == (n[0] == ' ') for o, n in zip(before, after)))
        self.assertIs(CorruptedEffect().lyric_decay(rows, 40, 0), rows)
