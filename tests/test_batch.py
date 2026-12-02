import threading
import unittest

from yinyang.batch import completed_batches


class BatchTests(unittest.TestCase):
    def test_fast_batch_arrives_before_slow_and_duplicates_are_removed(self):
        release = threading.Event()

        def fetch(items):
            if items == ('slow',):
                release.wait(3)
            return items

        batches = completed_batches(['slow', 'fast', 'fast'], fetch, batch_size=1, max_workers=2)
        try:
            self.assertEqual(next(batches).items, ('fast',))
        finally:
            release.set()
        self.assertEqual(next(batches).items, ('slow',))
        with self.assertRaises(StopIteration):
            next(batches)

    def test_failures_are_not_silent_empty_results(self):
        def fail(_items):
            raise RuntimeError('private provider detail')
        result = list(completed_batches(['A'], fail))[0]
        self.assertEqual(result.error, 'RuntimeError')
        self.assertIsNone(result.values)

    def test_invalid_limits(self):
        with self.assertRaises(ValueError):
            list(completed_batches(['A'], lambda x: x, batch_size=0))
