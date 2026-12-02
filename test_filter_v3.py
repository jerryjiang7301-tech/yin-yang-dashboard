import os
import tempfile
import time
import unittest
from datetime import date, timedelta
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox

from filter_engine import evaluate_rule, parse_expression, requirements, run_pipeline
from filter_store import FilterStore
from filter_transfer import export_v3, parse_v3
from foundation import Foundation, THRESHOLD
from layout_transfer import export_code
from main import Window
from bootstrap import initialize_v3


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.asof = "2026-11-27"
        day = date.fromisoformat(self.asof)
        self.history = [{"date": (day - timedelta(days=19-i)).isoformat(), "close": i + 1} for i in range(20)]
        self.record = {"ticker": "688981.SH", "is_st": False, "quote": {"time": self.asof + " 15:00:00", "tradeStatus": "交易"}, "history": self.history}

    def test_builtin_and_custom_rules(self):
        node = {"kind": "price_ma", "params": {"period": 20}, "expression": "price > ma and non_st and trading and non_bj"}
        self.assertEqual(evaluate_rule(node, self.record, self.asof)[0], "通过")
        self.assertTrue(requirements([node])["history"])
        self.assertTrue(requirements([node])["quotes"])
        self.assertEqual(evaluate_rule({**node, "expression": "price < ma"}, self.record, self.asof)[0], "未通过")
        missing = {**self.record, "quote": {"time": "2026-11-26", "tradeStatus": "交易"}}
        self.assertEqual(evaluate_rule(node, missing, self.asof)[0], "待核验")
        self.assertEqual(evaluate_rule(node, {**self.record, "history": self.history[:-1]}, self.asof)[0], "待核验")
        self.assertEqual(evaluate_rule({"kind": "volume_surge", "params": {}}, self.record, self.asof)[0], "待核验")
        self.assertEqual(evaluate_rule({"kind": "earnings", "params": {}}, self.record, self.asof)[0], "待核验")

    def test_turnover_threshold_and_missing(self):
        node = {"kind": "turnover", "params": {"min_yi": 3.0}}
        def quote(amount, stamp=None):
            return {"quote": {"time": stamp or self.asof + " 10:00:00", "amount": amount}}
        self.assertEqual(evaluate_rule(node, quote(299999999), self.asof)[0], "未通过")
        self.assertEqual(evaluate_rule(node, quote(300000000), self.asof)[0], "未通过")
        self.assertEqual(evaluate_rule(node, quote(300000001), self.asof)[0], "通过")
        self.assertEqual(evaluate_rule({**node, "params": {"min_yi": 5}}, quote(400000000), self.asof)[0], "未通过")
        self.assertEqual(evaluate_rule(node, quote(None), self.asof)[0], "待核验")
        self.assertEqual(evaluate_rule(node, quote(400000000, "2026-11-26 15:00"), self.asof)[0], "待核验")
        self.assertEqual(evaluate_rule(node, quote(float("nan")), self.asof)[0], "待核验")
        expression = {**node, "expression": "amount_yi > min_yi"}
        self.assertEqual(evaluate_rule(expression, quote(300000000), self.asof)[0], "未通过")
        self.assertEqual(evaluate_rule(expression, quote(300000001), self.asof)[0], "通过")
        self.assertIn("amount", requirements([expression])["history_fields"])
        self.assertEqual(evaluate_rule(node, {"history": [{"date": self.asof, "amount": 300000001}]}, self.asof)[0], "通过")

    def test_turnover_replay_uses_only_accumulated_amount(self):
        from board_engine import replay_frames
        stock = {"ticker": "000027.SZ", "name": "测试"}
        group = {"scope": "阳盘|energy", "title": "能源", "stocks": [stock], "nodes": [{"kind": "turnover", "params": {"min_yi": 3}}]}
        bars = {stock["ticker"]: [{"date": self.asof + " 09:30", "close": 10, "volume": 1, "amount": 100000000},
                                    {"date": self.asof + " 09:31", "close": 10, "volume": 1, "amount": 200000001}]}
        frames = replay_frames([group], bars, {stock["ticker"]: []}, {}, self.asof)
        self.assertEqual([frame["rows"][0]["status"] for frame in frames], ["未通过", "通过"])

    def test_live_price_strictly_above_dynamic_ma_and_missing(self):
        from board_engine import evaluate_tick
        group = {"scope": "阳盘|energy", "title": "能源", "nodes": [
            {"kind": "price_ma", "params": {"period": 20}, "expression": "price > ma"}]}
        stock = {"ticker": "000027.SZ", "name": "深圳能源"}
        previous = [{"date": (date.fromisoformat(self.asof) - timedelta(days=i)).isoformat(), "close": 10.01}
                    for i in range(19, 0, -1)]
        def evaluate(price):
            return evaluate_tick(group, stock, {"time": self.asof+" 10:00:00", "price": price}, previous, False, self.asof, realtime=True)
        self.assertEqual(evaluate(10.02)["status"], "通过")
        self.assertEqual(evaluate(10.01)["status"], "未通过")
        self.assertEqual(evaluate(10.00)["status"], "未通过")
        self.assertEqual(evaluate(None)["status"], "待核验")

    def test_restricted_code_and_types(self):
        for source in ["__import__('os').system('whoami')", "price.__class__", "other_volume > 0", "[x for x in []]", "9" * 400]:
            with self.subTest(source=source), self.assertRaises(ValueError):
                parse_expression(source)
        node = {"kind": "exclude_bj", "params": {}, "expression": "non_bj and price"}
        self.assertEqual(evaluate_rule(node, self.record, self.asof)[0], "待核验")
        self.assertEqual(evaluate_rule({**node, "expression": "non_bj or trading"}, {**self.record, "quote": {}}, self.asof)[0], "待核验")

    def test_order_and_no_future_lookahead(self):
        stocks = [{"ticker": "688981.SH", "name": "中芯国际"}, {"ticker": "430001.BJ", "name": "测试"}]
        nodes = [{"kind": "exclude_bj", "params": {}}, {"kind": "volume_surge", "params": {}}]
        result = run_pipeline(stocks, nodes, {}, self.asof)
        self.assertEqual([(s["passed"], s["failed"], s["unknown"]) for s in result["stages"]], [(1, 1, 0), (0, 0, 1)])
        later = self.history + [{"date": "2026-11-28", "close": 0.1}]
        node = {"kind": "price_ma", "params": {"period": 20}}
        self.assertEqual(evaluate_rule(node, {**self.record, "history": later}, self.asof)[0], "通过")

    def test_volume_surge_reference_window_and_expression(self):
        node = {"kind": "volume_surge", "params": {"period": 5}}
        day = date.fromisoformat(self.asof)
        rows = [{"date": (day - timedelta(days=5-i)).isoformat(), "volume": value} for i, value in enumerate([100, 100, 100, 100, 100, 151])]
        record = {"history": rows}
        self.assertEqual(evaluate_rule(node, record, self.asof)[0], "通过")
        self.assertEqual(evaluate_rule(node, {"history": rows[:-1] + [{**rows[-1], "volume": 150}]}, self.asof)[0], "未通过")
        self.assertEqual(evaluate_rule(node, {"history": rows[1:]}, self.asof)[0], "待核验")
        self.assertEqual(evaluate_rule(node, {"history": rows + [{"date": self.asof, "volume": 200}]}, self.asof)[0], "待核验")
        self.assertEqual(evaluate_rule(node, {"history": rows + [{"date": "2026-11-28", "volume": 1}]}, self.asof)[0], "通过")
        edited = {**node, "expression": "volume > vol_ma * 2"}
        self.assertEqual(evaluate_rule(edited, record, self.asof)[0], "未通过")
        self.assertIn("volume", requirements([edited])["history_fields"])
        self.assertEqual(evaluate_rule({"kind": "volume_surge", "params": {}}, record, self.asof)[0], "待核验")


class StorageTests(unittest.TestCase):
    def test_turnover_default_and_region_threshold_can_be_changed(self):
        with tempfile.TemporaryDirectory() as root:
            store = FilterStore(Foundation(root))
            store.save_default("turnover", {"min_yi": 5.0})
            node = store.create("turnover")
            self.assertEqual(node["params"]["min_yi"], 5.0)
            scope = store.scope("阳盘", "energy")
            store.save_nodes(scope, [node])
            node["params"]["min_yi"] = 3.0
            store.save_nodes(scope, [node])
            self.assertEqual(FilterStore(Foundation(root)).nodes(scope)[0]["params"]["min_yi"], 3.0)

    def test_v2_migration_is_read_only_and_only_once(self):
        with tempfile.TemporaryDirectory() as parent:
            old = os.path.join(parent, "old")
            new = os.path.join(parent, "new")
            os.mkdir(old)
            previous = Foundation(old)
            sid = next(iter(previous.industries))
            previous.assign(sid, "过去/upstream")
            before = previous.path.read_bytes()
            initialize_v3(new, old)
            migrated = Foundation(new)
            self.assertEqual(migrated.state["assignments"][sid], "过去/upstream")
            migrated.assign(sid, "现在/downstream")
            initialize_v3(new, old)
            self.assertEqual(Foundation(new).state["assignments"][sid], "现在/downstream")
            with open(previous.path, "rb") as source:
                self.assertEqual(source.read(), before)

    def test_v3_and_legacy_transfer(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            original, target = Foundation(a), Foundation(b)
            store = FilterStore(original)
            scope = store.scope("阳盘", "过去/upstream")
            node = store.create("price_ma")
            node["expression"] = "price > ma and non_st"
            store.save_nodes(scope, [node])
            result = parse_v3(export_v3(original), target.industries)
            self.assertEqual(result["filterPlansV3"]["plans"][scope][0]["expression"], node["expression"])
            target.import_layout(result)
            self.assertEqual(FilterStore(target).nodes(scope), [node])
            old = parse_v3(export_code(original), target.industries)
            target.import_layout(old)
            self.assertEqual(FilterStore(target).nodes(scope), [node])
            self.assertEqual(FilterStore(target).nodes(store.scope("阴盘", "过去/upstream")), [])
            bad = {**node, "expression": "__import__('os')"}
            with self.assertRaises(ValueError):
                store.save_nodes(scope, [bad])
            self.assertEqual(store.nodes(scope), [node])


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_edit_expression_and_order(self):
        with tempfile.TemporaryDirectory() as folder:
            window = Window(folder, enable3d=False, enable_concepts=False)
            workspace = window.filter_workspace
            workspace.add_node("exclude_bj", 0)
            workspace.add_node("volume_surge", 1)
            workspace.add_node("price_ma", 2)
            self.assertEqual([n["kind"] for n in workspace.nodes], ["exclude_bj", "volume_surge", "price_ma"])
            workspace.reorder_visual(0, 2)
            self.assertEqual([n["kind"] for n in workspace.nodes], ["price_ma", "exclude_bj", "volume_surge"])
            workspace.pipeline.setCurrentRow(0)
            workspace.expression.setPlainText("non_st and price > ma")
            workspace.save_expression()
            self.assertEqual(workspace.store.nodes(workspace.scope_key)[-1]["expression"], "non_st and price > ma")
            workspace.expression.setPlainText("__import__('os')")
            with patch("filter_workspace.QMessageBox.warning") as warning:
                workspace.save_expression()
                warning.assert_called_once()
            self.assertEqual(workspace.store.nodes(workspace.scope_key)[-1]["expression"], "non_st and price > ma")
            workspace.plane.setCurrentIndex(1)
            self.assertEqual(workspace.nodes, [])
            workspace.plane.setCurrentIndex(0)
            self.assertEqual(workspace.nodes[-1]["expression"], "non_st and price > ma")
            window.close()

    def test_volume_editor_and_legacy_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            window = Window(folder, enable3d=False, enable_concepts=False)
            workspace = window.filter_workspace
            workspace.add_node("volume_surge", 0)
            self.assertEqual(workspace.nodes[0]["params"], {"period": 5})
            self.assertEqual(workspace.expression.toPlainText(), "volume > vol_ma * 1.5")
            workspace.change_period("node", workspace.nodes[0]["id"], "volume_surge", 10)
            workspace.expression.setPlainText("volume > vol_ma * 2")
            workspace.save_expression()
            saved = workspace.store.nodes(workspace.scope_key)[0]
            self.assertEqual(saved["params"], {"period": 10})
            self.assertEqual(saved["expression"], "volume > vol_ma * 2")
            legacy = {"id": "old-pending", "kind": "volume_surge", "params": {}}
            workspace.store.save_nodes(workspace.scope_key, [legacy])
            workspace.scope_changed()
            self.assertIn("待定义", workspace.pipeline.item(0).text())
            self.assertEqual(evaluate_rule(workspace.nodes[0], {}, "2026-11-27")[0], "待核验")
            window.close()

    def test_pipeline_runs_asynchronously_for_current_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            window = Window(folder, enable3d=False, enable_concepts=False)
            sid = next(iter(window.data.industries))
            stock = next(item for item in window.data.stocks.values() if item["industry_id"] == sid)
            window.data.stocks = {stock["ticker"]: stock}
            window.move_industry(sid, "过去/upstream")
            window.workflow.confirm(1)
            window.refresh_workflow()
            ticker = window.data.universe()[0]["ticker"]
            day = "2026-11-27"
            window.data.replace_snapshot({"date": day, "records": {ticker: {"date": day, "free_float_mv": THRESHOLD}}}, [ticker])
            window.render_all()
            window.workflow.confirm(2)
            window.refresh_workflow()
            workspace = window.filter_workspace
            self.assertTrue(workspace.result_tree.isHidden())
            workspace.result_toggle.click()
            self.assertFalse(workspace.result_tree.isHidden())
            workspace.result_toggle.click()
            self.assertTrue(workspace.result_tree.isHidden())
            from PySide6.QtCore import QDate
            workspace.day.setDate(QDate(2026, 11, 27))
            workspace.add_node("exclude_bj", 0)
            workspace.add_node("volume_surge", 1)
            def fake_snapshot(stocks, nodes, asof, progress):
                return {"records": {}, "warnings": [], "dataVol": 0, "asof": asof}
            with patch("filter_workspace.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes), patch("filter_workspace.load_snapshot", side_effect=fake_snapshot):
                workspace.run_filters()
                deadline = time.monotonic() + 5
                while workspace.worker and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(.01)
            self.assertIsNone(workspace.worker)
            self.assertEqual(workspace.result["stocks"][0]["status"], "待核验")
            self.assertEqual(workspace.result["stages"][0]["passed"], 1)
            self.assertEqual(workspace.result_tree.topLevelItemCount(), 1)
            self.assertFalse(workspace.result_tree.isHidden())
            self.assertTrue(workspace.result_toggle.isChecked())
            workspace.result_toggle.click()
            self.assertTrue(workspace.result_tree.isHidden())
            workspace.result_toggle.click()
            self.assertFalse(workspace.result_tree.isHidden())
            workspace.invalidate()
            self.assertTrue(workspace.result_tree.isHidden())
            self.assertEqual(workspace.result_tree.topLevelItemCount(), 0)
            window.close()


if __name__ == "__main__":
    unittest.main()
