"""Offline scoring, persistence, and per-region separation checks."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from board_engine import evaluate_tick
from filter_store import FilterStore
from filter_transfer import export_v3, parse_v3
from foundation import Foundation
from main import Window


class FakeScore:
    def fields(self, ticker, snapshot):
        return {"current_score": 3, "score_display": "3", "score_tooltip": "起量评分", "score_asof": snapshot["time"]}


class AestheticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_aesthetic_never_filters_and_only_adds_when_satisfied(self):
        stock = {"ticker": "000027.SZ", "name": "测试"}
        node = {"id": "amount", "kind": "turnover", "params": {"min_yi": 3}}
        group = {"scope": "阳盘|energy", "title": "能源", "nodes": [], "aesthetic_nodes": [node]}
        def evaluate(amount):
            return evaluate_tick(group, stock, {"time": "2026-11-27 10:00:00", "price": 10, "amount": amount}, [], False, "2026-11-27", score_book=FakeScore())
        passed = evaluate(300000001)
        self.assertEqual((passed["status"], passed["current_score"], passed["score_display"]), ("通过", 4, "4"))
        failed = evaluate(100000000)
        self.assertEqual((failed["status"], failed["current_score"]), ("通过", 3))
        unknown = evaluate(None)
        self.assertEqual((unknown["status"], unknown["current_score"], unknown["score_display"]), ("通过", None, ""))
        self.assertIn("待核验", unknown["score_tooltip"])
        group["aesthetic_nodes"].append({"id": "exchange", "kind": "exclude_bj", "params": {}})
        self.assertEqual(evaluate(300000001)["current_score"], 5)
        group["nodes"] = [{"id": "required", "kind": "turnover", "params": {"min_yi": 5}}]
        self.assertEqual(evaluate(400000000)["status"], "未通过")

    def test_independent_regions_and_code_roundtrip(self):
        with tempfile.TemporaryDirectory() as root:
            foundation = Foundation(root)
            store = FilterStore(foundation)
            yang, yin = store.scope("阳盘", "energy"), store.scope("阴盘", "energy")
            first = store.create("turnover")
            second = store.create("turnover")
            store.save_both(yang, [first], [])
            store.save_both(yin, [], [second])
            self.assertEqual(store.nodes(yang)[0]["kind"], store.aesthetic_nodes(yin)[0]["kind"])
            with self.assertRaises(ValueError):
                store.save_both(yang, [first], [second])
            with self.assertRaises(ValueError):
                store.save_both(yin, [], [{**second, "points": 2}])
            exported = parse_v3(export_v3(foundation), foundation.industries)
            self.assertEqual(exported["filterPlansV3"]["aestheticPlans"][yin][0]["kind"], "turnover")

    def test_ui_aesthetic_parameters_persist(self):
        with tempfile.TemporaryDirectory() as root:
            window = Window(root, enable3d=False, enable_concepts=False)
            workspace = window.filter_workspace
            workspace.add_aesthetic("turnover", 0)
            self.assertEqual(workspace.aesthetic_pipeline.count(), 1)
            node = workspace.aesthetic_nodes[0]
            workspace.change_turnover("aesthetic", node["id"], 3.0)
            saved = workspace.store.aesthetic_nodes(workspace.scope_key)[0]
            self.assertEqual(saved["params"]["min_yi"], 3.0)
            self.assertNotIn("points", saved)
            window.close()


if __name__ == "__main__":
    unittest.main()
