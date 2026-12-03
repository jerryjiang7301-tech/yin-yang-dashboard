import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

from demo_seed import make_demo_seed
from main import Window
from portfolio_demo import demo_chart, demo_concepts, prepare_demo, start_demo_replay


class PortfolioDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_fictional_universe(self):
        seed = make_demo_seed()
        self.assertEqual(len(seed['stocks']), 96)
        self.assertTrue(all(stock['ticker'].startswith('SIM') for stock in seed['stocks']))

    def test_demo_tags_preserve_missing_vs_known_empty(self):
        self.assertIsNone(demo_concepts(13))
        self.assertEqual(demo_concepts(11), ())
        self.assertTrue(set(demo_concepts(1)) > set(demo_concepts(3)))

    def test_chart_is_bounded_by_replay_time(self):
        data = demo_chart('SIM0049.SZ', '2026-03-10 13:05:00')
        stamps = [row['date'][11:] for row in data['minute']]
        self.assertEqual((stamps[0], stamps[119], stamps[120], stamps[-1]),
                         ('09:30:00', '11:29:00', '13:00:00', '13:05:00'))
        self.assertEqual(data['daily'][-1]['close'], data['minute'][-1]['close'])
        self.assertEqual(data['daily'][-1]['volume'], sum(row['volume'] for row in data['minute']))
        earlier = demo_chart('SIM0049.SZ', '2026-03-10 11:35:00')
        self.assertEqual(earlier['minute'], data['minute'][:120])
        pre = demo_chart('SIM0049.SZ', '2026-03-10 09:00:00')
        self.assertEqual(pre['daily'], data['prior'])
        self.assertGreater(len(pre['daily']), 30)
        for b in data['daily'] + data['minute']:
            self.assertLessEqual(b['low'], min(b['open'], b['close']))
            self.assertGreaterEqual(b['high'], max(b['open'], b['close']))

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
            for frame in (board.frames[0], board.frames[9], board.frames[-1]):
                row = next(r for r in frame['rows'] if r['ticker'] == 'SIM0049.SZ')
                chart = board.chart_panel.replay_source(row['ticker'], frame['time'])
                self.assertEqual(chart['minute'][-1]['close'], row['price'])
                self.assertEqual(chart['minute'][-1]['date'], frame['time'])
            board.stop()
            window.close()
