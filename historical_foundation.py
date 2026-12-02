"""Build a read-only historical split without altering the live foundation."""
import copy
import math

from board_engine import all_groups


def snapshot_foundation(foundation):
    frozen = copy.copy(foundation)
    frozen.state = copy.deepcopy(foundation.state)
    frozen.snapshot = copy.deepcopy(foundation.snapshot)
    frozen.stocks = dict(foundation.stocks)
    return frozen


def historical_groups(foundation, session, client, progress=lambda *_: None, cancelled=lambda: False):
    tickers = [stock["ticker"] for stock in foundation.universe()]
    allowed = set(tickers)
    if cancelled():
        raise InterruptedError("回放已停止")
    def report(done, total):
        if cancelled():
            raise InterruptedError("回放已停止")
        progress(done, total)
    result = client.caps(tickers, report, asof=session)
    if result.get("date") != session or result.get("failedBatches"):
        raise ValueError("历史市值请求未完整完成，无法开始回放")
    records = {}
    for ticker, item in result.get("records", {}).items():
        value = item.get("free_float_mv") if isinstance(item, dict) else None
        if ticker in allowed and type(value) in (int, float) and math.isfinite(value) and value > 0:
            records[ticker] = value
    if not records:
        raise ValueError("所选日期未取得有效市值")
    foundation.snapshot = {"field": "free_float_mv", "requestedDate": session, "records": records}
    missing = len(tickers) - len(records)
    groups = all_groups(foundation)
    unconfigured = [group["title"] for group in groups if group["stocks"] and not group["nodes"]]
    if unconfigured:
        raise ValueError(f"历史底盘有 {len(unconfigured)} 个区域缺少筛选方案，请先配置")
    return groups, missing
