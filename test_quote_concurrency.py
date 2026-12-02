import threading
import time
import unittest
from board_data import quotes


class FakeClient:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = self.maximum = 0

    def post(self, endpoint, payload):
        with self.lock:
            self.active += 1
            self.maximum = max(self.maximum, self.active)
        time.sleep(.08)
        with self.lock:
            self.active -= 1
        codes = payload["codes"].split(",")
        return {"tables": [{"thscode": code, "time": ["2026-11-27 10:00:00"],
                            "table": {"latest": [10], "tradeStatus": ["交易"], "changeRatio": [1], "amount": [100]}}
                           for code in codes]}


class QuoteConcurrencyTest(unittest.TestCase):
    def test_bounded_concurrency_and_complete_results(self):
        client = FakeClient()
        groups = [{"stocks": [{"ticker": f"{n:06d}.SZ"} for n in range(1000)]}]
        batches = []
        progress = []
        output = quotes(groups, client, on_batch=lambda batch: batches.append(len(batch)),
                        progress=lambda done, total: progress.append((done, total)))
        self.assertEqual(len(output), 1000)
        self.assertEqual(batches, [200] * 5)
        self.assertEqual(progress, [(n, 1000) for n in range(200, 1001, 200)])
        self.assertGreaterEqual(client.maximum, 2)
        self.assertLessEqual(client.maximum, 3)

    def test_failure_is_not_misreported_as_complete(self):
        class Failure(FakeClient):
            def post(self, *_args):
                raise RuntimeError("network")
        with self.assertRaisesRegex(RuntimeError, "network"):
            quotes([{"stocks": [{"ticker": "000001.SZ"}]}], Failure())


if __name__ == "__main__":
    unittest.main()
