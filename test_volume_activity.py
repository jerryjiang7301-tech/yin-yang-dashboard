from datetime import date, timedelta
import os
import random
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from board_data import quotes
from board_engine import replay_frames
from filter_engine import evaluate_rule, requirements, run_pipeline
from main import Window
from volume_activity import VolumeProfile, activity_result

PARAMS = {"lookback": 60, "multiple": 1.8, "min_score": 1}
NODE = {"kind": "volume_activity", "params": PARAMS}
DAY = "2026-11-30"


def history(tail, prefix=300, initial=100):
    values = [initial]*prefix + tail
    start = date.fromisoformat(DAY)-timedelta(days=len(values)-1)
    return [{"date": (start+timedelta(days=i)).isoformat(), "volume": volume, "close": 10}
            for i, volume in enumerate(values)]


class VolumeActivityTests(unittest.TestCase):
    def result(self, tail, **kwargs):
        return activity_result({"history": history(tail, **kwargs)}, DAY, PARAMS)

    def test_two_doubles_plus_one_shared_bonus(self):
        result = self.result([180, 170, 160, 200, 360, 330, 310])
        self.assertEqual(result["score"], 3)
        self.assertEqual(result["base_score"], 2)
        self.assertEqual(result["bonus"], 1)
        self.assertEqual([item["kind"] for item in result["sets"]], ["倍量", "倍量"])

    def test_mixed_gradient_and_double(self):
        result = self.result([120, 140, 160, 150, 200, 360, 330, 310])
        self.assertEqual(result["score"], 3)
        self.assertEqual([item["kind"] for item in result["sets"]], ["梯量", "倍量"])

    def test_gradient_needs_four_bars_and_today_counts(self):
        self.assertEqual(self.result([110, 120])["score"], 0)
        self.assertEqual(self.result([110, 120, 130])["score"], 2)
        self.assertEqual(self.result([110, 120, 120])["score"], 0)
        self.assertEqual(self.result([180])["score"], 1)
        self.assertEqual(self.result([179.99])["score"], 0)

    def test_same_baseline_is_never_counted_twice(self):
        result = self.result([180, 190, 200])
        self.assertEqual(len(result["sets"]), 1)
        self.assertEqual(result["sets"][0]["kind"], "倍量")
        self.assertEqual(result["score"], 2)

    def test_distinct_baselines_can_overlap(self):
        result = self.result([110, 120, 130, 140])
        self.assertEqual(result["base_score"], 2)
        self.assertEqual(len({item["baseline_date"] for item in result["sets"]}), 2)

    def test_one_historical_exception_and_today_are_separate(self):
        self.assertEqual(self.result([180, 80, 120, 110, 50])["base_score"], 1)
        self.assertEqual(self.result([180, 80, 120, 110, 50, 50])["base_score"], 0)
        self.assertEqual(self.result([180, 80, 120, 90, 130])["base_score"], 0)

    def test_bonus_requires_sustained_coverage_for_every_set(self):
        result = self.result([180, 170, 160, 200, 600, 550, 510], prefix=300, initial=1000)
        self.assertEqual(result["base_score"], 1)
        self.assertEqual(result["bonus"], 0)
        rows = history([100]*60+[180, 170, 160, 200, 600, 550, 510], initial=500)
        result = activity_result({"history": rows}, DAY, PARAMS)
        self.assertEqual(result["base_score"], 2)
        self.assertEqual([item["above_ma250"] for item in result["sets"]], [False, True])
        self.assertEqual([item["ma250_coverage"]["qualifies"] for item in result["sets"]], [False, True])
        self.assertEqual(result["bonus"], 0)
        self.assertEqual(result["score"], 2)

    def test_unknown_ma_keeps_base_but_not_an_invented_bonus(self):
        rows = history([180, 170, 160], prefix=59)
        result = activity_result({"history": rows}, DAY, PARAMS)
        self.assertEqual(result["base_score"], 1)
        self.assertIsNone(result["score"])
        self.assertEqual(evaluate_rule(NODE, {"history": rows}, DAY)[0], "通过")
        self.assertEqual(evaluate_rule({**NODE, "params": {**PARAMS, "min_score": 2}}, {"history": rows}, DAY)[0], "待核验")

    def test_missing_conflicting_and_future_data(self):
        rows = history([180])
        expected = activity_result({"history": rows}, DAY, PARAMS)
        future = {"date": "2026-12-01", "volume": 1}
        self.assertEqual(activity_result({"history": rows+[future]}, DAY, PARAMS), expected)
        self.assertIsNone(activity_result({"history": rows+[dict(rows[-1], volume=181)]}, DAY, PARAMS)["score"])
        self.assertIsNone(activity_result({"history": rows[:-2]+[dict(rows[-2], volume=None), rows[-1]]}, DAY, PARAMS)["score"])

    def test_whole_lot_boundary_stays_unknown(self):
        rows = history([18000], initial=10001)
        result = activity_result({"history": rows, "volume_precision": 100}, DAY, PARAMS)
        self.assertIsNone(result["score"])
        self.assertEqual(evaluate_rule(NODE, {"history": rows, "volume_precision": 100}, DAY)[0], "待核验")

    def test_decimal_multiple_includes_exact_boundary(self):
        result = activity_result({"history": history([55], initial=50)}, DAY, {**PARAMS, "multiple": 1.1})
        self.assertEqual(result["base_score"], 1)

    def test_lookback_baseline_and_pipeline_details(self):
        rows = history([180]+[170]*61)
        self.assertEqual(activity_result({"history": rows}, DAY, PARAMS)["score"], 0)
        rows = history([120, 140, 160, 150, 200, 360, 330, 310])
        stock = {"ticker": "000027.SZ", "name": "深圳能源"}
        output = run_pipeline([stock], [NODE], {stock["ticker"]: {"history": rows}}, DAY)
        self.assertEqual(output["stocks"][0]["activity_score"], 3)
        self.assertEqual(output["passed"], 1)
        self.assertEqual(requirements([NODE])["max_period"], 309)

    def test_replay_only_counts_at_threshold_crossing(self):
        stock = {"ticker": "000027.SZ", "name": "深圳能源"}
        group = {"scope": "阳盘|energy", "title": "能源", "stocks": [stock], "nodes": [NODE]}
        prior = history([100])[:-1]
        bars = {stock["ticker"]: [{"date": DAY+" 09:30", "close": 10, "volume": 179},
                                  {"date": DAY+" 09:35", "close": 10, "volume": 1}]}
        frames = replay_frames([group], bars, {stock["ticker"]: prior}, {}, DAY)
        self.assertEqual([frame["rows"][0]["activity_score"] for frame in frames], [0, 1])
        self.assertEqual([frame["rows"][0]["status"] for frame in frames], ["未通过", "通过"])

    def test_live_lots_are_normalized_to_shares(self):
        class Client:
            def post(self, endpoint, payload):
                assert "volume" in payload["indicators"]
                return {"tables": [{"thscode": "000027.SZ", "time": [DAY+" 10:00"],
                                    "table": {"volume": [180], "latest": [10], "amount": [180000], "tradeStatus": ["交易"]}}]}
        group = {"stocks": [{"ticker": "000027.SZ"}], "nodes": [NODE]}
        quote = quotes([group], Client())["000027.SZ"]
        self.assertEqual(quote["volume"], 18000)
        self.assertEqual(quote["volume_precision"], 100)

    def test_palette_has_one_activity_and_editable_parameters(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as root:
            window = Window(root, enable3d=False, enable_concepts=False)
            workspace = window.filter_workspace
            labels = [workspace.palette.item(i).text() for i in range(workspace.palette.count())]
            self.assertEqual([label for label in labels if "起量" in label], ["起量"])
            workspace.add_node("volume_activity", 0)
            workspace.inspect_node(workspace.pipeline.item(0), None)
            self.assertIn("activity_score", workspace.expression.toPlainText())
            self.assertEqual(workspace.form.rowCount(), 4)
            workspace.change_activity_param("node", workspace.nodes[0]["id"], "lookback", 30)
            self.assertEqual(workspace.store.nodes(workspace.scope_key)[0]["params"]["lookback"], 30)
            window.close()

    def test_optimized_profile_matches_direct_reference(self):
        rng = random.Random(5518)
        for _ in range(100):
            tail, previous = [], 100
            for _ in range(60):
                previous = max(1, round(previous*rng.choice([.8, .95, 1, 1.1, 1.8])))
                tail.append(previous)
            values = [100]*250 + tail
            events = []
            for base in range(len(values)-60, len(values)-1):
                triggers = []
                if values[base+1]*10 >= values[base]*18:
                    triggers.append(base+1)
                if base+3 < len(values) and all(values[i] > values[i-1] for i in range(base+1, base+4)):
                    triggers.append(base+3)
                if triggers and sum(value < values[base] for value in values[base+1:-1]) <= 1:
                    above = [values[i] > sum(values[i-249:i+1])/250 for i in range(base+1, len(values)-1)]
                    events.append(len(values)-base-1 >= 3 and sum(not flag for flag in above) <= 1)
            expected = len(events)+int(bool(events) and all(events))
            actual = activity_result({"history": history(tail, prefix=250)}, DAY, PARAMS)
            self.assertEqual(actual["score"], expected)


if __name__ == "__main__":
    unittest.main()
