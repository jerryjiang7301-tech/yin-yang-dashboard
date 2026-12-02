"""Time-bounded iFinD chart data. Replay never displays later intraday bars."""
import math
from datetime import datetime, time, timedelta

from board_engine import SHANGHAI
from provider import IFindNoData, number, rows


def chart_data(client, ticker, asof, cached_prior=None, cached_minute=None):
    cutoff = datetime.fromisoformat(str(asof))
    if cutoff.tzinfo is not None:
        cutoff = cutoff.astimezone(SHANGHAI).replace(tzinfo=None)
    day = cutoff.date()
    end = min(cutoff, datetime.combine(day, time(15, 0)))
    prior = day - timedelta(days=1)
    daily_payload = {"codes": ticker, "indicators": "open,high,low,close,volume",
                     "startdate": (day - timedelta(days=650)).isoformat(), "enddate": prior.isoformat(),
                     "functionpara": {"Interval": "D", "Fill": "Omit", "CPS": "2", "baseDate": day.isoformat(), "Currency": "RMB"}}
    if cached_prior is None:
        try:
            daily_rows = rows(client.post("cmd_history_quotation", daily_payload))
        except IFindNoData:
            daily_rows = []
    else:
        daily_rows = []
    daily = {item["date"]: dict(item) for item in (cached_prior or []) if item["date"] < day.isoformat()}
    for row in daily_rows:
        try:
            date = str(row["date"])[:10]
            parsed_date = datetime.fromisoformat(date).date()
        except (KeyError, TypeError, ValueError):
            continue
        if parsed_date >= day or row.get("ticker") != ticker:
            continue
        item = {key: number(row.get(key)) for key in ("open", "high", "low", "close", "volume")}
        if any(item[key] is None or item[key] <= 0 for key in ("open", "high", "low", "close")):
            continue
        item["date"] = date
        if date in daily and daily[date] != item:
            raise ValueError("日线存在重复冲突")
        daily[date] = item
    minute = {}
    for item in cached_minute or []:
        try:
            stamp = datetime.fromisoformat(item["date"])
            if stamp.date() == day and stamp <= end:
                minute[item["date"]] = dict(item)
        except (KeyError, TypeError, ValueError):
            continue
    if end.time() >= time(9, 30):
        start = max(datetime.combine(day, time(9, 30)), datetime.fromisoformat(max(minute))) if minute else datetime.combine(day, time(9, 30))
        payload = {"codes": ticker, "indicators": "open,high,low,close,volume",
                   "starttime": start.strftime("%Y-%m-%d %H:%M:%S"), "endtime": end.strftime("%Y-%m-%d %H:%M:%S"),
                   "functionpara": {"Interval": "1", "Fill": "Omit"}}
        try:
            minute_rows = rows(client.post("high_frequency", payload))
        except IFindNoData:
            minute_rows = []
        new_minutes = {}
        for row in minute_rows:
            try:
                stamp = datetime.fromisoformat(str(row["date"]))
            except (KeyError, TypeError, ValueError):
                continue
            if stamp.tzinfo is not None:
                stamp = stamp.astimezone(SHANGHAI).replace(tzinfo=None)
            if row.get("ticker") != ticker or stamp.date() != day or stamp > end or stamp.time() < time(9, 30):
                continue
            item = {key: number(row.get(key)) for key in ("open", "high", "low", "close", "volume")}
            if any(item[key] is None or item[key] <= 0 for key in ("open", "high", "low", "close")):
                continue
            if item["volume"] is not None and (not math.isfinite(item["volume"]) or item["volume"] < 0):
                item["volume"] = None
            item["date"] = stamp.strftime("%Y-%m-%d %H:%M:%S")
            if item["date"] in new_minutes and new_minutes[item["date"]] != item:
                raise ValueError("分钟行情存在重复冲突")
            new_minutes[item["date"]] = item
        minute.update(new_minutes)
    ordered = [minute[key] for key in sorted(minute)]
    prior_candles = [daily[key] for key in sorted(daily)]
    candles = list(prior_candles)
    if ordered:
        volumes = [item["volume"] for item in ordered]
        candles.append({"date": day.isoformat(), "open": ordered[0]["open"],
                        "high": max(item["high"] for item in ordered), "low": min(item["low"] for item in ordered),
                        "close": ordered[-1]["close"], "volume": sum(volumes) if all(v is not None for v in volumes) else None})
    return {"ticker": ticker, "asof": end.strftime("%Y-%m-%d %H:%M:%S"), "daily": candles, "prior": prior_candles, "minute": ordered}
