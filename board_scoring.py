"""Display-only score cache; never participates in admission or first-emergence identity."""
import math

from volume_activity import RULE_VERSION
from volume_score_api import VolumeActivityScorer

SCORE_PARAMS = {"lookback": 60, "multiple": 1.8}
SCORE_HISTORY = SCORE_PARAMS["lookback"] + 248


def empty_score(reason="当前有效成交量不可用"):
    return {"current_score": None, "score_display": "", "score_tooltip": reason,
            "score_asof": None, "score_rule_version": RULE_VERSION}


class ScoreBook:
    def __init__(self, histories, session, *, trading_dates=None, calendar_error="", params=None):
        self.session = session
        self.params = dict(SCORE_PARAMS if params is None else params)
        self.cache_key = (RULE_VERSION, session, self.params["lookback"], self.params["multiple"])
        # Freeze the history inputs once; later corrections require a new book.
        self.histories = {ticker: tuple((str(row.get("date", ""))[:10], row.get("volume"))
                                       for row in rows) for ticker, rows in histories.items()}
        self.trading_dates = tuple(trading_dates) if trading_dates is not None else None
        self.calendar_error = calendar_error
        self.scorers, self.results = {}, {}

    def scorer(self, ticker):
        if ticker not in self.scorers:
            rows = [{"date": day, "volume": volume} for day, volume in self.histories.get(ticker, ())]
            self.scorers[ticker] = VolumeActivityScorer(rows, self.session, trading_dates=self.trading_dates, **self.params)
        return self.scorers[ticker]

    def fields(self, ticker, snapshot):
        stamp, volume = str(snapshot.get("time") or ""), snapshot.get("volume")
        if self.calendar_error:
            return empty_score(self.calendar_error)
        if stamp[:10] != self.session or type(volume) not in (int, float) or not math.isfinite(volume) or volume < 0:
            return empty_score()
        precision = snapshot.get("volume_precision", 0)
        key = (volume, precision)
        cached = self.results.get(ticker)
        if cached is None or cached[0] != key:
            result = self.scorer(ticker).score(volume, volume_precision=precision)
            self.results[ticker] = (key, result)
        else:
            result = cached[1]
        return {"current_score": result["current_score"], "score_display": result["score_display"],
                "score_tooltip": result["summary"] + f"；规则V{RULE_VERSION}；截至 {stamp}",
                "score_asof": stamp, "score_rule_version": RULE_VERSION}
