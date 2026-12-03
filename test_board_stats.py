import unittest

from board_stats import distributions, market_concept_intersections, module_concepts, rank_concept_stocks


class BoardStatsTest(unittest.TestCase):
    def test_module_concepts_use_all_tags_and_sort_matches(self):
        rows = [{"ticker": "a", "name": "甲"}, {"ticker": "a", "name": "甲"}, {"ticker": "b", "name": "乙"},
                {"ticker": "c", "name": "丙"}, {"ticker": "d", "name": "丁"}]
        tags = {"a": ["机器人", "芯片", "算力", "机器人"], "b": ["芯片", "算力"], "c": None, "d": []}
        snapshot = module_concepts(rows, lambda ticker: {"tags": tags[ticker]})
        self.assertEqual(snapshot["counts"], {"机器人": 1, "芯片": 2, "算力": 2})
        self.assertEqual((len(snapshot["stocks"]), snapshot["missing"], snapshot["empty"]), (4, 1, 1))
        ranked = rank_concept_stocks(snapshot, ["机器人", "芯片", "算力"])
        self.assertEqual([(row["ticker"], row["hits"]) for row in ranked], [("a", 3), ("b", 2)])
        self.assertEqual(rank_concept_stocks(snapshot, []), [])

    def test_market_intersections_include_all_tags_and_distinguish_missing(self):
        stocks = {"a": {}, "b": {}, "c": {}, "d": {}}
        result = market_concept_intersections(stocks, {"a": ["算力", "通信", "芯片", "通信"], "b": ["芯片", "通信"], "c": []})
        self.assertEqual((result["total"], result["missing"], result["empty"]), (4, 1, 1))
        self.assertEqual(result["pairs"][("芯片", "通信")], ["a", "b"])
        self.assertEqual(result["pairs"][("算力", "芯片")], ["a"])

    def test_unique_stocks_and_distinct_missing_concepts(self):
        rows = [{"ticker": "a", "level3": "芯片"}, {"ticker": "a", "level3": "芯片"},
                {"ticker": "b", "level3": "芯片"}, {"ticker": "c", "level3": ""},
                {"ticker": "d", "level3": "电力"}]
        values = {"a": ["算力", "通信", "未计入"], "b": None, "c": [], "d": ["算力", "算力"]}
        result = distributions(rows, lambda ticker: {"tags": values[ticker]})
        self.assertEqual(result["total"], 4)
        self.assertEqual(result["industries"], {"芯片": 2, "电力": 1})
        self.assertEqual(result["missing_industry"], 1)
        self.assertEqual(result["concepts"], {"算力": 2, "通信": 1})
        self.assertEqual(result["missing_concept"], 1)
        self.assertEqual(result["no_concept"], 1)


if __name__ == "__main__":
    unittest.main()
