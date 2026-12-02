"""Dependency-free scoring API, independent from filtering and market-data access."""
from datetime import date
import math

from volume_activity import RULE_VERSION, VolumeProfile, activity_result, activity_explanation


class VolumeActivityScorer:
    def __init__(self, daily_history, asof, *, lookback=60, multiple=1.8, trading_dates=None):
        date.fromisoformat(asof)
        if type(lookback) is not int or not 4 <= lookback <= 250:
            raise ValueError("lookback must be an integer from 4 to 250")
        if type(multiple) not in (int, float) or not math.isfinite(multiple) or not 1 < multiple <= 10:
            raise ValueError("multiple must be finite, greater than 1 and at most 10")
        self.asof = asof
        self.params = {"lookback": lookback, "multiple": multiple}
        if trading_dates is not None:
            calendar = set(trading_dates)
            for day in calendar:
                date.fromisoformat(day)
            if asof not in calendar:
                raise ValueError("asof must be a trading date")
            daily_history = list(daily_history)
            present = {str(row.get("date", ""))[:10] for row in daily_history}
            daily_history += [{"date": day, "volume": None} for day in sorted(calendar) if day < asof and day not in present]
        self.profile = VolumeProfile(daily_history, asof)

    def score(self, today_volume, *, volume_precision=0):
        if type(volume_precision) not in (int, float) or not math.isfinite(volume_precision) or volume_precision < 0:
            raise ValueError("volume_precision must be finite and nonnegative")
        result = activity_result({"volume_profile": self.profile,
                                  "history": [{"date": self.asof, "volume": today_volume}],
                                  "volume_precision": volume_precision}, self.asof, self.params)
        score, base = result["score"], result["base_score"]
        floor = score if score is not None else base
        return {**result, "rule_id": "volume_activity", "rule_version": RULE_VERSION,
                "asof": self.asof, "current_score": score, "score_floor": floor,
                "score_complete": score is not None,
                "score_display": str(score) if score is not None else f">={floor}" if floor else "",
                "summary": activity_explanation(result)}


def score_volume_activity(daily_history, asof, today_volume, *, lookback=60, multiple=1.8, volume_precision=0, trading_dates=None):
    """Convenience API; retain VolumeActivityScorer for repeated intraday updates."""
    return VolumeActivityScorer(daily_history, asof, lookback=lookback, multiple=multiple, trading_dates=trading_dates).score(
        today_volume, volume_precision=volume_precision)
