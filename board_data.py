"""Batch iFinD data access for the board; no implicit trading actions."""
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import math

from filter_engine import requirements
from provider import IFind, IFindNoData, number, rows
from volume_activity import VolumeProfile
from board_scoring import ScoreBook, SCORE_HISTORY


def _chunks(values, size):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _post_with_empty_retry(client, endpoint, payload):
    try:
        return client.post(endpoint, payload)
    except IFindNoData:
        time.sleep(.3)
        return client.post(endpoint, payload)


def static_eligible_groups(groups, st):
    """Only skip definite failures of unconditional per-region static rules."""
    result = []
    for group in groups:
        rules = {node["kind"] for node in group["nodes"]
                 if not node.get("expression") or
                 (node["kind"] == "exclude_st" and node["expression"].strip() == "non_st") or
                 (node["kind"] == "exclude_bj" and node["expression"].strip() == "non_bj")}
        stocks = [stock for stock in group["stocks"]
                  if not ("exclude_st" in rules and st.get(stock["ticker"]) is True)
                  and not ("exclude_bj" in rules and stock["ticker"].upper().endswith(".BJ"))]
        result.append({**group, "stocks": stocks})
    return result


def preparation_coverage(groups, prepared, session):
    """Count stocks with missing static inputs; real-time status is checked at open."""
    eligible = static_eligible_groups(groups, prepared.get("st", {}))
    tickers, unknown = set(), set()
    for group in eligible:
        needs = requirements(group["nodes"])
        for stock in group["stocks"]:
            ticker = stock["ticker"]
            tickers.add(ticker)
            if needs["names"] and type(prepared.get("st", {}).get(ticker)) is not bool:
                unknown.add(ticker)
            if "close" in needs["history_fields"]:
                closes = {}
                invalid = False
                for row in prepared.get("history", {}).get(ticker, []):
                    try:
                        day = str(row["date"])[:10]
                        date.fromisoformat(day)
                        close = float(row["close"])
                        if day >= session or not math.isfinite(close) or close <= 0:
                            continue
                        if day in closes and closes[day] != close:
                            invalid = True
                        closes[day] = close
                    except (KeyError, TypeError, ValueError):
                        continue
                if invalid or len(closes) < needs["max_period"] - 1:
                    unknown.add(ticker)
            if needs["volume_activity"]:
                profile = prepared.get("volume_profiles", {}).get(ticker)
                if profile is None or profile.error or len(profile.volumes) < needs["max_period"]-1:
                    unknown.add(ticker)
    return {"eligible": len(tickers), "unknown": len(unknown)}


def score_calendar(client, start, session, keep):
    key = (start.isoformat(), session)
    cache = getattr(client, "_matrix_score_calendars", {})
    if key not in cache:
        try:
            result = _post_with_empty_retry(client, "cmd_history_quotation", {
                "codes": "000001.SH", "indicators": "close", "startdate": start.isoformat(),
                "enddate": (date.fromisoformat(session) - timedelta(days=1)).isoformat(),
                "functionpara": {"Interval": "D", "Fill": "Omit"}})
            days = set()
            for row in rows(result):
                stamp = str(row.get("date") or "")[:10]
                if row.get("ticker") == "000001.SH" and stamp and stamp < session:
                    date.fromisoformat(stamp)
                    days.add(stamp)
            if not days:
                return None
            cache[key] = tuple(sorted(days))
            client._matrix_score_calendars = cache
        except (RuntimeError, ValueError, TypeError):
            return None
    return [*cache[key][-keep:], session]


def prepare(groups, session, client=None, seed=None, prune_static=False, progress=lambda *_: None, cancelled=lambda: False, scoring=False):
    client = client or IFind()
    stocks = {s["ticker"]: s for group in groups for s in group["stocks"]}
    tickers = list(stocks)
    nodes = [node for group in groups for node in group["nodes"] + group.get("aesthetic_nodes", [])]
    needs = requirements(nodes)
    st, regions = {}, {}
    name_tickers = tickers if needs["names"] else []
    for offset, batch in enumerate(_chunks(name_tickers, 15)):
        if cancelled():
            raise InterruptedError("盘前准备已停止")
        try:
            result = _post_with_empty_retry(client, "smart_stock_picking", {"searchstring": ",".join(batch) + " 股票简称", "searchtype": "stock"})
        except IFindNoData:
            progress("股票状态", min((offset + 1) * 15, len(name_tickers)), len(name_tickers))
            continue
        for row in rows(result):
            ticker, name = row.get("ticker"), row.get("股票简称")
            if ticker not in stocks or ticker not in batch:
                continue
            if not isinstance(name, str) or not name.strip():
                continue
            name = name.strip().upper()
            if name.startswith(("*ST", "ST", "S*ST", "SST")):
                st[ticker] = True
            elif not (name.startswith("退") or "退市" in name):
                st[ticker] = False
        progress("股票状态", min((offset + 1) * 15, len(name_tickers)), len(name_tickers))
    active = static_eligible_groups(groups, st) if prune_static else groups
    history_tickers = list(dict.fromkeys(s["ticker"] for group in active for s in group["stocks"]))
    hist = {ticker: [] for ticker in history_tickers}
    day = date.fromisoformat(session)
    fields = (set(needs["history_fields"]) - {"amount"}) | {"close"}
    period = max(needs["max_period"], SCORE_HISTORY + 1 if scoring else 0)
    if scoring:
        fields.add("volume")
    start = day - timedelta(days=max(120, period * 3 + 30))
    for offset, batch in enumerate(_chunks(history_tickers, 40)):
        if cancelled():
            raise InterruptedError("盘前准备已停止")
        try:
            data = _post_with_empty_retry(client, "cmd_history_quotation", {"codes": ",".join(batch), "indicators": ",".join(sorted(fields)),
                "startdate": start.isoformat(), "enddate": (day - timedelta(days=1)).isoformat(),
                "functionpara": {"Interval": "D", "Fill": "Omit", "CPS": "2", "baseDate": session, "Currency": "RMB"}})
        except IFindNoData:
            progress("历史行情", min((offset + 1) * 40, len(history_tickers)), len(history_tickers))
            continue
        for row in rows(data):
            ticker, stamp = row.get("ticker"), str(row.get("date") or "")[:10]
            if ticker in hist and ticker in batch and stamp and stamp < session:
                hist[ticker].append({"date": stamp, "close": number(row.get("close")), "volume": number(row.get("volume"))})
        progress("历史行情", min((offset + 1) * 40, len(history_tickers)), len(history_tickers))
    if needs["volume_activity"] or scoring:
        keep = max(60, period-1)
        hist = {ticker: sorted(values, key=lambda row: row["date"])[-keep:] for ticker, values in hist.items()}
    profiles = {ticker: VolumeProfile(values, session) for ticker, values in hist.items()} if needs["volume_activity"] else {}
    result = {"history": hist, "st": st, "regions": regions, "concepts": {}, "volume_profiles": profiles}
    if scoring:
        progress("评分日历", 0, 1)
        calendar = score_calendar(client, start, session, keep)
        result["score_book"] = ScoreBook(hist, session, trading_dates=calendar,
            calendar_error="评分交易日历未取得，未假设历史连续" if calendar is None else "")
        progress("评分日历", 1, 1)
    return result


def minutes(groups, session, client, interval=1):
    if interval not in (1, 5):
        raise ValueError("不支持的分钟周期")
    tickers = list(dict.fromkeys(s["ticker"] for group in groups for s in group["stocks"]))
    found = {ticker: [] for ticker in tickers}
    for batch in _chunks(tickers, 10):
        def fetch(period, end):
            try:
                data = _post_with_empty_retry(client, "high_frequency", {"codes": ",".join(batch), "indicators": "close,volume,amount",
                    "starttime": session + " 09:30:00", "endtime": session + " " + end,
                    "functionpara": {"Interval": str(period), "Fill": "Omit"}})
            except IFindNoData:
                return []
            return [row for row in rows(data) if row.get("ticker") in batch]
        opening = fetch(1, "09:30:00") if interval == 5 else []
        opening_by_ticker = {}
        for row in opening:
            if str(row.get("date") or "")[:16] == session + " 09:30":
                opening_by_ticker[row["ticker"]] = row
        for row in opening_by_ticker.values():
            found[row["ticker"]].append({"date": row.get("date"), "close": number(row.get("close")), "volume": number(row.get("volume")), "amount": number(row.get("amount"))})
        for row in fetch(interval, "15:00:00"):
            ticker = row["ticker"]
            stamp = str(row.get("date") or "")[:16]
            if interval == 5 and stamp == session + " 09:30":
                continue
            item = {"date": row.get("date"), "close": number(row.get("close")), "volume": number(row.get("volume")), "amount": number(row.get("amount"))}
            if interval == 5 and stamp == session + " 09:35" and ticker in opening_by_ticker:
                first = opening_by_ticker[ticker]
                for field in ("volume", "amount"):
                    initial = number(first.get(field))
                    if item[field] is not None and initial is not None:
                        difference = item[field] - initial
                        if difference < -max(.01, abs(item[field]) * 1e-9):
                            raise ValueError("开盘分钟数据与五分钟数据冲突")
                        item[field] = max(0, difference)
                    elif item[field] is not None:
                        item[field] = None
            found[ticker].append(item)
    return found


def quotes(groups, client, on_batch=None, progress=lambda *_: None, include_volume=False):
    tickers = list(dict.fromkeys(s["ticker"] for group in groups for s in group["stocks"]))
    use_volume = include_volume or requirements([node for group in groups for node in group.get("nodes", [])])["volume_activity"]
    def fetch(batch):
        found = {}
        try:
            data = _post_with_empty_retry(client, "real_time_quotation", {"codes": ",".join(batch), "indicators": "latest,tradeStatus,changeRatio,amount" + (",volume" if use_volume else "")})
        except IFindNoData:
            return found
        for row in rows(data):
            ticker = row.get("ticker")
            if ticker in batch:
                lots = number(row.get("volume")) if use_volume and ticker.endswith((".SH", ".SZ")) else None
                found[ticker] = {"time": row.get("date"), "price": number(row.get("latest")), "volume": lots*100 if lots is not None and lots >= 0 else None,
                                 "volume_precision": 100 if lots is not None else 0,
                                 "tradeStatus": row.get("tradeStatus"), "change": number(row.get("changeRatio")), "amount": number(row.get("amount"))}
        return found
    batches = list(_chunks(tickers, 200))
    found = {}
    if not batches:
        return found
    with ThreadPoolExecutor(max_workers=min(3, len(batches)), thread_name_prefix="ifind-quotes") as executor:
        futures = {executor.submit(fetch, batch): len(batch) for batch in batches}
        processed = 0
        for future in as_completed(futures):
            batch_result = future.result()
            found.update(batch_result)
            if on_batch:
                on_batch(batch_result)
            processed += futures[future]
            progress(processed, len(tickers))
    return found
