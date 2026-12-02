import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import base64
import json
import unittest
from datetime import timedelta

from PySide6.QtWidgets import QApplication
from yinyang.app import Dashboard
from yinyang.layout import decode_layout, encode_layout
from yinyang.replay import demo_times, frame


class ReplayTests(unittest.TestCase):
    def test_markets_have_half_day_and_china_lunch_break(self):
        us, cn = demo_times('US'), demo_times('CN')
        self.assertEqual((len(us), len(cn)), (180, 180))
        self.assertEqual(us[0].strftime('%H:%M %z'), '09:30 -0400')
        self.assertEqual(cn[119].strftime('%H:%M'), '11:29')
        self.assertEqual(cn[120].strftime('%H:%M'), '13:00')
        self.assertEqual(us[1] - us[0], timedelta(minutes=1))

    def test_incremental_quotes_and_metadata(self):
        first = frame('US', 0)
        self.assertEqual(len(first), 2)
        self.assertTrue(all(row['concept'] is None for row in first))
        later = frame('US', 5)
        self.assertEqual(len(later), 6)
        self.assertTrue(all(row['concept'] is not None and row['simulated'] for row in later))
        self.assertEqual(later, frame('US', 5))
        with self.assertRaises(IndexError):
            frame('US', 180)

    def test_layout_roundtrip_and_validation(self):
        value = {'Technology': 'Present', 'Industrials': 'Past'}
        code = encode_layout(value)
        self.assertEqual(decode_layout(code), value)
        self.assertNotIn('token', json.loads(base64.urlsafe_b64decode(code[5:])))
        with self.assertRaises(ValueError):
            decode_layout('YYD1:invalid!')
        with self.assertRaises(ValueError):
            encode_layout({'Industry': ['wrong']})


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_native_window_steps_and_market_reset(self):
        window = Dashboard(with_3d=False)
        try:
            self.assertEqual(window.table.rowCount(), 2)
            window.advance()
            self.assertEqual(window.table.rowCount(), 4)
            self.assertIn('09:31 ET', window.clock.text())
            window.market.setCurrentText('CN')
            self.assertEqual(window.minute, 0)
            self.assertIn('09:30 China', window.clock.text())
            window.industry.setCurrentText('Technology')
            window.area.setCurrentText('Future')
            self.assertEqual(window.assignments['Technology'], 'Future')
        finally:
            window.timer.stop()
            window.close()


if __name__ == '__main__':
    unittest.main()
