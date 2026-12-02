"""Intraday signals: explicit plans, time-safe minute replay, and sticky events."""
import copy
import hashlib
import json
import math
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from filter_engine import run_pipeline, evaluate_rule, RULES
from filter_store import FilterStore
from volume_activity import VolumeProfile, RULE_VERSION
from board_scoring import ScoreBook, empty_score

SHANGHAI = ZoneInfo("Asia/Shanghai")


def all_groups(foundation):
    store = FilterStore(foundation)
    split = foundation.split()
    output = []
    for plane in ("阳盘", "阴盘"):
        for module, name, block in foundation.modules():
            scope = store.scope(plane, module)
            nodes = store.nodes(scope)
            stocks = [{**stock, "free_float_mv": cap} for stock, cap in split[module][plane]]
            title = f"{block} · {plane} · {name}" if block == "政策实" else f"{name} · {plane}"
            output.append({"scope": scope, "title": title, "stocks": stocks, "nodes": nodes, "aesthetic_nodes": store.aesthetic_nodes(scope)})
    return output


def configured_groups(foundation):
    return [group for group in all_groups(foundation) if group["nodes"] and group["stocks"]]


def event_configuration_id(groups):
    """Event identity depends on membership and rule semantics, not transient quotes."""
    canonical = []
    for group in sorted(groups, key=lambda item: item["scope"]):
        nodes = [{key: node[key] for key in ("kind", "params", "expression") if key in node} for node in group["nodes"]]
        for node in nodes:
            if node["kind"] == "volume_activity":
                node["rule_version"] = RULE_VERSION
        canonical.append({"scope": group["scope"], "tickers": sorted(s["ticker"] for s in group["stocks"]), "nodes": nodes})
    encoded = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def during_market(when):
    local = when.astimezone(SHANGHAI)
    current = local.time().replace(tzinfo=None)
    return local.weekday() < 5 and (time(9, 30) <= current <= time(11, 30) or time(13, 0) <= current <= time(15, 0))


def before_market(when):
    local = when.astimezone(SHANGHAI)
    current = local.time().replace(tzinfo=None)
    return local.weekday() < 5 and time(8, 0) <= current < time(9, 30)


def during_lunch(when):
    local = when.astimezone(SHANGHAI)
    current = local.time().replace(tzinfo=None)
    return local.weekday() < 5 and time(11, 30) < current < time(13, 0)


def fresh_quote(stamp, when, seconds=45):
    try:
        parsed = datetime.fromisoformat(str(stamp))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=SHANGHAI)
        delta = (when.astimezone(SHANGHAI) - parsed.astimezone(SHANGHAI)).total_seconds()
        return -5 <= delta <= seconds
    except (TypeError, ValueError):
        return False


def evaluate_tick(group, stock, snapshot, history, is_st, session, *, realtime=False, volume_profile=None, score_book=None):
    price = snapshot.get("price")
    volume = snapshot.get("volume")
    daily = [row for row in history if str(row.get("date", ""))[:10] < session]
    daily.append({"date": session, "close": price, "volume": volume})
    record = {"history": daily, "quote": {"time": snapshot.get("time"), "tradeStatus": snapshot.get("tradeStatus"), "amount": snapshot.get("amount")}}
    record.update(volume_profile=volume_profile, volume_precision=snapshot.get("volume_precision", 0) if realtime else 0)
    if type(is_st) is bool:
        record["is_st"] = is_st
    result = run_pipeline([stock], group["nodes"], {stock["ticker"]: record}, session)["stocks"][0]
    value = dict(stock)
    value.update(scope=group["scope"], group=group["title"], time=snapshot.get("time"),
                 price=price, change=snapshot.get("change"), amount=snapshot.get("amount"), status=result["status"], reason=result["reason"])
    for key in ("activity_score", "activity"):
        value[key] = result.get(key)
    value.update(score_book.fields(stock["ticker"], snapshot) if score_book is not None else empty_score("评分历史尚未准备"))
    aesthetic = group.get("aesthetic_nodes", [])
    if aesthetic:
        bonus, unknown, details = 0, False, []
        for node in aesthetic:
            status, reason = evaluate_rule(node, {**record, "ticker": stock["ticker"]}, session)
            if status == "通过":
                bonus += 1
            elif status == "待核验":
                unknown = True
            details.append(f"{RULES[node['kind']]['name']}：{status}" + (" +1分" if status == "通过" else "") + f"（{reason}）")
        base = value.get("current_score")
        value["score_tooltip"] = value.get("score_tooltip", "") + "\n审美：" + "；".join(details)
        if type(base) is int and not unknown:
            value["current_score"] = base + bonus
            value["score_display"] = str(base + bonus)
            value["score_tooltip"] += f"\n起量 {base}分 + 审美 {bonus}分"
        else:
            value["current_score"] = None
            value["score_display"] = ""
    prior = {}
    for item in daily[:-1]:
        try:
            day = str(item["date"])[:10]
            close = float(item["close"])
            if day >= session or not math.isfinite(close) or close <= 0:
                continue
            if day in prior and prior[day] != close:
                prior = {}
                break
            prior[day] = close
        except (KeyError, TypeError, ValueError):
            continue
    dates = sorted(prior)
    for period in (3, 5, 20, 60):
        value[f"change_{period}"] = (price / prior[dates[-period]] - 1) * 100 if price and len(dates) >= period else None
    return value


def emergence_candidates(rows, *, demo=False, live=False):
    # Both modes require an explicit caller; no implicit signal generation.
    return [row for row in rows if row.get("status") == "通过"] if demo or live else []


def event_key(row):
    return row["scope"], row["ticker"]


def add_events(events, rows):
    changed = False
    for row in rows:
        key = event_key(row)
        if row["status"] == "通过" and key not in events:
            events[key] = copy.deepcopy(row)
            changed = True
    return changed


def replay_frames(groups, bars, histories, st_states, session, *, score_book=None, interval=None):
    """Only use bars and cumulative volume that were available by each minute."""
    by_ticker = {}
    for group in groups:
        for stock in group["stocks"]:
            by_ticker.setdefault(stock["ticker"], []).append((group, stock))
    scheduled = {}
    for ticker, data in bars.items():
        if ticker not in by_ticker:
            continue
        unique = {}
        for bar in data:
            stamp = str(bar.get("date") or "")
            if stamp[:10] != session:
                continue
            try:
                parsed = datetime.fromisoformat(stamp)
                close = float(bar["close"])
                if not math.isfinite(close) or close <= 0:
                    continue
            except (TypeError, ValueError, KeyError):
                continue
            try:
                volume = float(bar["volume"])
                if not math.isfinite(volume) or volume < 0:
                    volume = None
            except (TypeError, ValueError, KeyError):
                volume = None
            try:
                amount = float(bar["amount"])
                if not math.isfinite(amount) or amount < 0:
                    amount = None
            except (TypeError, ValueError, KeyError):
                amount = None
            if stamp in unique and unique[stamp] != (close, volume, amount):
                raise ValueError("分钟行情有重复冲突，停止回放")
            unique[stamp] = (close, volume, amount)
        for stamp, (close, volume, amount) in unique.items():
            scheduled.setdefault(stamp, []).append((ticker, close, volume, amount))
    cumulative = {}
    book = score_book or ScoreBook(histories, session)
    last_prices = {}
    if interval in (1, 5) and score_book is not None:
        for first, last in ((570, 690), (780 + interval, 900)):
            for minute in range(first, last + 1, interval):
                scheduled.setdefault(f"{session} {minute // 60:02d}:{minute % 60:02d}", [])
        # Normalize seconds before detecting absent bars at expected frame boundaries.
        normalized = {}
        for stamp, values in scheduled.items():
            normalized.setdefault(stamp[:16], []).extend(values)
        scheduled = normalized
    accumulated_amount = {}
    profiles = {ticker: VolumeProfile(histories.get(ticker, []), session) for ticker, matches in by_ticker.items()
                if any(node["kind"] == "volume_activity" for group, _ in matches for node in group["nodes"] + group.get("aesthetic_nodes", []))}
    frames = []
    for stamp in sorted(scheduled):
        results = []
        actual = {ticker: (close, volume, amount) for ticker, close, volume, amount in scheduled[stamp]}
        tickers = by_ticker if interval in (1, 5) and score_book is not None else actual
        for ticker in tickers:
            close, volume, amount = actual.get(ticker, (last_prices.get(ticker), None, None))
            last_prices[ticker] = close
            previous_volume = cumulative.get(ticker, 0.0)
            cumulative[ticker] = previous_volume + volume if previous_volume is not None and volume is not None else None
            previous_amount = accumulated_amount.get(ticker, 0.0)
            accumulated_amount[ticker] = previous_amount + amount if previous_amount is not None and amount is not None else None
            previous = [x for x in histories.get(ticker, []) if x.get("date", "") < session and x.get("close")]
            previous.sort(key=lambda x: x["date"])
            prior = previous[-1]["close"] if previous else None
            change = (close / prior - 1) * 100 if prior and close else None
            # A zero-volume minute is not evidence of a halt or of active trading.
            snapshot = {"time": stamp, "price": close, "volume": cumulative[ticker], "amount": accumulated_amount[ticker], "tradeStatus": "交易" if volume is not None and volume > 0 else None, "change": change}
            for group, stock in by_ticker[ticker]:
                value = evaluate_tick(group, stock, snapshot, histories.get(ticker, []), st_states.get(ticker), session,
                                      volume_profile=profiles.get(ticker), score_book=book)
                if ticker not in actual:
                    value.update(status="待核验", reason="当前回放帧行情缺失", **empty_score("回放累计成交量缺失"))
                results.append(value)
        frames.append({"time": stamp, "rows": results})
    return frames
