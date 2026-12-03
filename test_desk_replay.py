import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
from board_engine import configured_groups
from desk_replay import DeskReplay
from foundation import Foundation
from portfolio_demo import build_frames, demo_concepts, prepare_demo


class ReplayTest(unittest.TestCase):
    def test_seek_and_change_rules_without_stale_events(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as root:
            prepare_demo(root)
            foundation = Foundation(root)
            desk = DeskReplay(foundation.structure(), configured_groups(foundation),
                              build_frames, demo_concepts, graphics=False)
            desk.timeline.setValue(8)
            j = next(i for i,r in enumerate(desk.rows) if r['ticker']=='SIM0049.SZ')
            desk.table.selectRow(j)
            self.assertEqual(desk.table.item(j,3).text(), 'Watching')
            desk.advance()
            self.assertEqual(desk.table.item(j,3).text(), 'New')
            self.assertEqual(desk.tape.item(0,1).text(),'104')
            desk.advance()
            self.assertEqual(desk.table.item(j,2).text(), '10:15')
            desk.timeline.setValue(8)
            self.assertEqual(desk.table.item(j,2).text(), '-')
            desk.limit.setValue(104)
            desk.rebuild()
            self.assertEqual(desk.timeline.value(), 0)
            desk.timeline.setValue(9)
            self.assertEqual(desk.table.item(j,3).text(), 'Watching')
            desk.advance()
            self.assertEqual(desk.table.item(j,2).text(), '10:20')
            desk.close()
