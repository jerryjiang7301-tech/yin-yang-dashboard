import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from chart_data import chart_data
from provider import IFind
from stock_chart import chart_rows


def response(ticker, stamps, values):
    return {"errorcode": 0, "tables": [{"thscode": ticker, "time": stamps,
            "table": {key: [row[index] for row in values] for index, key in enumerate(("open", "high", "low", "close", "volume"))}}]}


class ChartDataTest(unittest.TestCase):
    def test_replay_never_shows_future_minutes_or_daily_close(self):
        class Client:
            def __init__(self):
                self.calls = []
            def post(self, endpoint, payload):
                self.calls.append((endpoint, payload))
                if endpoint == "cmd_history_quotation":
                    return response("000027.SZ", ["2026-11-26", "2026-11-27"], [[9, 10, 8, 9, 10], [99, 99, 99, 99, 10]])
                return response("000027.SZ", ["2026-11-27 09:30", "2026-11-27 09:31"], [[10, 10, 10, 10, 1], [99, 99, 99, 99, 1]])
        client = Client()
        result = chart_data(client, "000027.SZ", "2026-11-27 09:30")
        self.assertEqual(client.calls[0][1]["enddate"], "2026-11-26")
        self.assertEqual(client.calls[1][1]["endtime"], "2026-11-27 09:30:00")
        self.assertEqual(len(result["minute"]), 1)
        self.assertEqual(result["daily"][-1]["close"], 10)

    def test_render_chart_and_metadata(self):
        data = [{"date": "2026-11-27", "open": 10, "high": 12, "low": 9, "close": 11, "volume": 100}]
        minute = [{**data[0], "date": "2026-11-27 09:30:00"}]
        self.assertNotIn("volumeAverage250", chart_rows(minute)[0])
        self.assertEqual(chart_rows(data)[0]["volume"], 100)
        client = IFind()
        payload = {"tables": [{"thscode": "000027.SZ", "table": {"所属概念": ["A;B;C"], "省份": ["广东省"]}}]}
        with patch.object(client, "post", return_value=payload):
            value = client.stock_metadata_many(["000027.SZ"])["000027.SZ"]
        self.assertEqual(value["concepts"][:2], ["A", "B"])
        self.assertEqual(value["region"], "广东省")

    def test_volume_ma_requires_250_known_bars(self):
        from datetime import date, timedelta
        data = [{"date": (date(2025, 1, 1) + timedelta(days=i)).isoformat(),
                 "open": 10, "high": 12, "low": 9, "close": 11, "volume": i + 1} for i in range(251)]
        result = chart_rows(data, True)
        self.assertNotIn("volumeAverage250", result[248])
        self.assertEqual(result[249]["volumeAverage250"], 125.5)
        self.assertEqual(result[250]["volumeAverage250"], 126.5)
        data[1]["volume"] = None
        result = chart_rows(data, True)
        self.assertNotIn("volume", result[1])
        self.assertNotIn("volumeAverage250", result[250])


if __name__ == "__main__":
    unittest.main()
