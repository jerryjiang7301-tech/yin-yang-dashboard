"""Point-in-time volume activity: one set per baseline, one shared MA250 bonus."""
from datetime import date
from decimal import Decimal
import math

RULE_VERSION = 2
MA_BONUS_MIN_DAYS = 3


def valid_volume(value):
    try:
        if isinstance(value, bool):
            return None
        value = float(value)
        return value if math.isfinite(value) and value >= 0 else None
    except (ValueError, TypeError):
        return None


def doubled(value, baseline, ratio):
    return Decimal(str(value)) >= Decimal(str(baseline))*Decimal(str(ratio))


class VolumeProfile:
    def __init__(self, history, asof):
        self.asof, self.error, self.cache = asof, "", {}
        clean = {}
        for row in history:
            try:
                day = str(row["date"])[:10]
                date.fromisoformat(day)
            except (ValueError, TypeError, KeyError):
                self.error = "成交量日期无效"
                continue
            if day >= asof:
                continue
            value = valid_volume(row.get("volume"))
            if day in clean and clean[day] != value:
                self.error = "成交量日线重复冲突"
            clean[day] = value
        self.days = sorted(clean)
        self.volumes = [clean[day] for day in self.days]
        self.sums, self.gaps = [0.0], [0]
        for value in self.volumes:
            self.sums.append(self.sums[-1] + (value or 0))
            self.gaps.append(self.gaps[-1] + int(value is None))
        self.ma_flags = []
        for index, value in enumerate(self.volumes):
            average = self.average(index)
            self.ma_flags.append(None if average is None or value is None else value > average)

    def ma_coverage(self, base):
        flags = self.ma_flags[base+1:]
        n = len(flags)+1
        above = sum(flag is True for flag in flags)
        failed = sum(flag is False for flag in flags)
        unknown = sum(flag is None for flag in flags)
        required = max(0, n-2)
        if n < MA_BONUS_MIN_DAYS:
            qualifies, reason = False, "持续区间不足3个交易日，暂不奖励"
        elif failed > 1:
            qualifies, reason = False, "历史超过1天未高于MA250"
        elif above >= required:
            qualifies, reason = True, "历史最多1天例外，当日单独豁免"
        else:
            qualifies, reason = None, "MA250历史成交量不足，无法确认奖励"
        return {"qualifies": qualifies, "days": n, "historical_days": len(flags),
                "above_days": above, "below_or_equal_days": failed, "unknown_days": unknown,
                "required_above_days": required, "current_day_exempt": True,
                "start_date": self.days[base+1] if base+1 < len(self.days) else self.asof,
                "end_date": self.asof, "reason": reason,
                "exception_dates": [self.days[base+1+i] for i, flag in enumerate(flags) if flag is False]}

    def average(self, index, current=None):
        if index == len(self.volumes):
            if index < 249 or self.gaps[index] != self.gaps[index-249]:
                return None
            return (self.sums[index] - self.sums[index-249] + current) / 250
        if index < 249 or self.gaps[index+1] != self.gaps[index-249]:
            return None
        return (self.sums[index+1] - self.sums[index-249]) / 250

    def candidates(self, lookback, ratio):
        key = (lookback, ratio)
        if key in self.cache:
            return self.cache[key]
        values, count = self.volumes, len(self.volumes)
        first = max(0, count+1-lookback)
        result = []
        for base in range(first, count):
            volume = values[base]
            if volume is None or volume <= 0:
                continue
            exceptions = [self.days[i] for i in range(base+1, count) if values[i] is not None and values[i] < volume]
            if len(exceptions) > 1:
                continue
            triggers = []
            if base+1 < count and values[base+1] is not None and doubled(values[base+1], volume, ratio):
                triggers.append((base+1, "倍量"))
            if base+3 < count and all(values[i] is not None and values[i] > values[i-1] for i in range(base+1, base+4)):
                triggers.append((base+3, "梯量"))
            if not triggers and base+1 != count and base+3 != count:
                continue
            result.append((base, exceptions, triggers, self.ma_coverage(base)))
        self.cache[key] = result
        return result

    def score(self, current, lookback=60, ratio=1.8):
        current = valid_volume(current)
        count = len(self.volumes)
        first = max(0, count+1-lookback)
        if self.error or count < lookback-1 or current is None or any(value is None for value in self.volumes[first:]):
            return {"score": None, "base_score": None, "bonus": None, "sets": [],
                    "reason": self.error or "观察窗口成交量不足或缺失"}
        sets = []
        for base, exceptions, historical, coverage in self.candidates(lookback, ratio):
            triggers = list(historical)
            if base+1 == count and doubled(current, self.volumes[base], ratio):
                triggers.append((count, "倍量"))
            if base+3 == count and self.volumes[base] < self.volumes[base+1] < self.volumes[base+2] < current:
                triggers.append((count, "梯量"))
            if not triggers:
                continue
            trigger, kind = min(triggers)
            amount = current if trigger == count else self.volumes[trigger]
            average = self.average(trigger, current)
            sets.append({"baseline_date": self.days[base], "baseline_volume": self.volumes[base],
                         "trigger_date": self.asof if trigger == count else self.days[trigger], "kind": kind,
                         "trigger_volume": amount, "ma250": average,
                         "above_ma250": None if average is None else amount > average,
                         "exceptions": exceptions, "ma250_coverage": coverage})
        flags = [item["ma250_coverage"]["qualifies"] for item in sets]
        bonus = 0 if not sets or False in flags else None if None in flags else 1
        score = None if bonus is None else len(sets)+bonus
        return {"rule_version": RULE_VERSION, "score": score, "base_score": len(sets), "bonus": bonus, "sets": sets,
                "reason": "MA250历史成交量不足" if bonus is None else ""}


def activity_result(record, asof, params):
    profile = record.get("volume_profile")
    if not isinstance(profile, VolumeProfile) or profile.asof != asof:
        profile = VolumeProfile(record.get("history") or [], asof)
    today = [row for row in record.get("history") or [] if str(row.get("date", ""))[:10] == asof]
    values = [valid_volume(row.get("volume")) for row in today]
    if not values or len(set(values)) != 1:
        return {"score": None, "base_score": None, "bonus": None, "sets": [], "reason": "当日成交量缺失或重复冲突"}
    result = profile.score(values[0], params["lookback"], params["multiple"])
    # The live feed reports whole lots; a boundary within the last lot stays unknown.
    precision = record.get("volume_precision", 0)
    if precision and values[0] is not None:
        upper = profile.score(values[0]+precision-1e-6, params["lookback"], params["multiple"])
        if (result["score"], result["base_score"]) != (upper["score"], upper["base_score"]):
            result = {**result, "score": None, "upper_score": upper["score"], "reason": "实时整手成交量处于计分边界"}
    return result


def activity_status(result, minimum):
    lower = result.get("score")
    if lower is None:
        lower = result.get("base_score")
    if lower is not None and lower >= minimum:
        return "通过"
    if result.get("score") is None:
        return "待核验"
    return "未通过"


def activity_explanation(result):
    if result.get("base_score") is None:
        return result["reason"]
    parts = [f"{item['kind']} {item['baseline_date']} → {item['trigger_date']}，MA250持续{item['ma250_coverage']['days']}日：{item['ma250_coverage']['reason']}" for item in result["sets"]]
    bonus = "待核验" if result["bonus"] is None else str(result["bonus"])
    return f"{result['base_score']}套 + MA250奖励{bonus}" + ("；" + "；".join(parts) if parts else "") + ("；"+result["reason"] if result["reason"] else "")
