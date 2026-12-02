"""Explicit, on-demand iFinD snapshots for one filter scope."""
from datetime import date, timedelta

from provider import IFind, rows
from filter_engine import requirements


def load_snapshot(stocks, nodes, asof, progress=lambda *_: None, client=None):
    client = client or IFind()
    when = date.fromisoformat(asof)
    required = requirements(nodes)
    tickers = list(dict.fromkeys(stock["ticker"] for stock in stocks))
    records = {ticker: {} for ticker in tickers}
    warnings = []
    tasks = []
    if required["names"]:
        tasks.extend(("names", tickers[i:i + 15]) for i in range(0, len(tickers), 15))
    if required["quotes"]:
        tasks.extend(("quotes", tickers[i:i + 100]) for i in range(0, len(tickers), 100))
    if required["history"]:
        tasks.extend(("history", tickers[i:i + 40]) for i in range(0, len(tickers), 40))
    for index, (kind, batch) in enumerate(tasks):
        try:
            if kind == "names":
                body = client.post("smart_stock_picking", {"searchstring": ",".join(batch) + " 股票简称", "searchtype": "stock"})
                allowed = set(batch)
                for row in rows(body):
                    ticker, name = row.get("ticker"), row.get("股票简称")
                    if ticker not in allowed or not isinstance(name, str) or not name.strip():
                        continue
                    name = name.strip().upper()
                    if name.startswith(("*ST", "ST", "S*ST", "SST")):
                        records[ticker]["is_st"] = True
                    elif not ("退市" in name or name.startswith("退")):
                        records[ticker]["is_st"] = False
            elif kind == "quotes":
                for ticker, value in client.quotes(batch).items():
                    if ticker in records:
                        records[ticker]["quote"] = value
            else:
                start = when - timedelta(days=max(120, required["max_period"] * 3 + 30))
                body = client.post("cmd_history_quotation", {"codes": ",".join(batch), "indicators": ",".join(required["history_fields"]),
                    "startdate": start.isoformat(), "enddate": asof,
                    "functionpara": {"Interval": "D", "Fill": "Omit", "CPS": "2", "baseDate": asof, "Currency": "RMB"}})
                for row in rows(body):
                    ticker = row.get("ticker")
                    if ticker in records and ticker in batch:
                        records[ticker].setdefault("history", []).append({"date": row.get("date"), "close": row.get("close"), "volume": row.get("volume"), "amount": row.get("amount")})
        except Exception:
            warnings.append(f"{kind} 数据获取失败，相关股票待核验")
        progress(index + 1, len(tasks))
    if required["names"]:
        for record in records.values():
            if str((record.get("quote") or {}).get("time") or "")[:10] != asof:
                record.pop("is_st", None)
    return {"records": records, "warnings": warnings, "dataVol": client.volume, "asof": asof}
