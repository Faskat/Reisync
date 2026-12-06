"""Line-diff console output: full redraw on first frame/resize, changed lines only after."""
import ctypes
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch


def _load_console():
    path = Path(__file__).resolve().parents[1] / 'lyrics_console.py'
    spec = importlib.util.spec_from_file_location('_test_lyrics_console_fw', path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'pyfiglet': types.SimpleNamespace(Figlet=MagicMock())}), \
         patch.object(ctypes, 'windll', MagicMock(), create=True), \
         patch.object(sys, 'stdin', MagicMock()), \
         patch.object(sys, 'stdout', MagicMock()), \
         patch.object(sys, 'argv', ['lyrics_console.py']):
        spec.loader.exec_module(module)
    return module


class FrameWriterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = _load_console()

    def test_first_frame_full_then_diff_then_nothing(self):
        w = self.c.FrameWriter()
        full = w.render(['a', 'b', 'c'])
        self.assertTrue(full.startswith(self.c.HOME))
        self.assertEqual(w.render(['a', 'B', 'c']), '\x1b[2;1HB' + self.c.CLEAR_EOL)
        self.assertEqual(w.render(['a', 'B', 'c']), '')

    def test_line_count_change_and_invalidate_force_full(self):
        w = self.c.FrameWriter()
        w.render(['a', 'b'])
        self.assertTrue(w.render(['a', 'b', 'c']).startswith(self.c.HOME))
        w.invalidate()
        self.assertTrue(w.render(['a', 'b', 'c']).startswith(self.c.HOME))


if __name__ == '__main__':
    unittest.main()
