"""Offline checks for the selected-module concept view."""
import os
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QRunnable
from PySide6.QtWidgets import QApplication

from main import Window
from metadata_worker import Signals


class FakeMetadata(QRunnable):
    def __init__(self, tickers, root):
        super().__init__()
        self.signals = Signals()

    def run(self):
        self.signals.batch.emit({"a": {"concepts": ["芯片", "通信", "算力", "机器人"], "region": "上海"}})
        self.signals.done.emit([])


class MarketConceptUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_selected_scope_counts_all_concepts_and_switches(self):
        with tempfile.TemporaryDirectory() as root:
            window = Window(root, enable3d=False, enable_concepts=False)
            board = window.board_workspace
            board.refresh_scopes()
            first, second = board.display_groups[:2]
            def add(scope, title, ticker, name):
                row = {"scope": scope, "group": title, "ticker": ticker, "name": name,
                       "time": "2026-11-27 10:00:00", "status": "通过"}
                board.events[(scope, ticker)] = row
                board.current[(scope, ticker)] = dict(row)
            add(first["scope"], first["title"], "a", "甲")
            add(first["scope"], first["title"], "b", "乙")
            add(first["scope"], first["title"], "missing", "丙")
            add(second["scope"], second["title"], "c", "丁")
            board.concept_cache = {"a": {"tags": ["芯片", "通信", "算力"], "text": "芯片、通信"},
                                   "b": {"tags": ["通信", "芯片"], "text": "通信、芯片"},
                                   "c": {"tags": ["电力"], "text": "电力"}}
            board.select_scene_scope(first["scope"])
            self.assertIn(first["title"] + " · 3只", board.concept_summary.text())
            self.assertIn("概念缺失 1只", board.concept_summary.text())
            self.assertEqual(board.concept_snapshot["counts"]["算力"], 1)
            self.assertEqual(board.concept_members.topLevelItemCount(), 2)
            self.assertTrue(board.concept_members.topLevelItem(0).text(0).startswith("甲"))
            self.assertEqual(board.concept_members.topLevelItem(0).text(4), "3/3")
            with patch.object(board.chart_panel, "open_stock") as open_chart:
                board.open_concept_stock(board.concept_members.topLevelItem(0), 0)
            self.assertEqual(open_chart.call_args.args[:2], ("a", "甲"))
            selected_rows = {index.row() for index in board.table.selectedIndexes()}
            self.assertIn(next(i for i, row in enumerate(board.model.rows) if row.get("ticker") == "a"), selected_rows)
            first_concept = board.concept_stats.topLevelItem(0)
            first_concept.setCheckState(0, Qt.CheckState.Unchecked)
            self.assertEqual(len(board.concept_selection), 2)
            board.current.pop((first["scope"], "b"))
            board.show_details()
            self.assertEqual(len(board.concept_selection), 2)
            self.assertIn(first["title"] + " · 2只", board.concept_summary.text())
            board.select_scene_scope(second["scope"])
            self.assertIn(second["title"] + " · 1只", board.concept_summary.text())
            self.assertEqual(board.concept_snapshot["counts"], {"电力": 1})
            self.assertTrue(board.concept_members.topLevelItem(0).text(0).startswith("丁"))
            window.close()

    def test_return_columns_visible_by_default_and_remain_configurable(self):
        with tempfile.TemporaryDirectory() as root:
            window = Window(root, enable3d=False, enable_concepts=False)
            board = window.board_workspace
            for key in ("change_3", "change_5", "change_20", "change_60"):
                self.assertTrue(board.column_actions[key].isChecked())
            board.column_actions["change_3"].setChecked(False)
            window.close()
            reopened = Window(root, enable3d=False, enable_concepts=False)
            self.assertFalse(reopened.board_workspace.column_actions["change_3"].isChecked())
            reopened.close()

    def test_enrichment_retains_full_stock_concepts(self):
        with tempfile.TemporaryDirectory() as root:
            window = Window(root, enable3d=False, enable_concepts=False)
            board = window.board_workspace
            window.enable_concepts = True
            with patch("board_workspace.MetadataWorker", FakeMetadata):
                board.schedule_enrichment([{"ticker": "a"}])
                deadline = time.monotonic() + 5
                while board.enrich_worker is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(.01)
            self.assertIsNone(board.enrich_worker)
            self.assertEqual(board.concept_cache["a"]["tags"], ["芯片", "通信", "算力", "机器人"])
            self.assertEqual(board.concept_cache["a"]["text"], "芯片、通信、算力、机器人")
            window.close()


if __name__ == "__main__":
    unittest.main()
