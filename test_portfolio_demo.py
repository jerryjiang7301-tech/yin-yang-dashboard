import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

from demo_seed import make_demo_seed
from main import Window
from portfolio_demo import prepare_demo, start_demo_replay


class PortfolioDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_fictional_universe(self):
        seed = make_demo_seed()
        self.assertEqual(len(seed['stocks']), 96)
        self.assertTrue(all(stock['ticker'].startswith('SIM') for stock in seed['stocks']))

    def test_replay_is_time_ordered_and_reveals_signals(self):
        with tempfile.TemporaryDirectory() as root:
            prepare_demo(root)
            window = Window(root, enable3d=False, enable_concepts=False)
            board = window.replay_workspace
            start_demo_replay(board)
            self.assertEqual(len(board.frames), 36)
            times = [frame['time'] for frame in board.frames]
            self.assertEqual(times, sorted(times))
            self.assertIn('11:25:00', times[23])
            self.assertIn('13:00:00', times[24])
            counts = [sum(row['status'] == '通过' for row in frame['rows']) for frame in board.frames]
            self.assertLess(counts[0], counts[-1])
            board.stop()
            window.close()
