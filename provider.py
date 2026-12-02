"""iFinD HTTP provider with operating-system credential storage."""
from __future__ import annotations

import math
import json
import os
import threading
import time
from datetime import date, timedelta

import keyring
import requests

from core import CONCEPTS, SERVICE, assets, now

BASE = "https://quantapi.51ifind.com/api/v1/"


class IFindNoData(RuntimeError):
    """The API accepted a request but returned no records for it."""


def network_error(error):
    if os.environ.get("IFIND_DEBUG_NETWORK") == "1":
        import sys
        pending, seen, details = [error], set(), []
        while pending and len(details) < 15:
            current = pending.pop(0)
            if id(current) in seen:
                continue
            seen.add(id(current))
            details.append(type(current).__name__ + (f"(errno={current.errno})" if isinstance(current, OSError) and isinstance(current.errno, int) else ""))
            trace = current.__traceback__
            while trace:
                frame = trace.tb_frame
                details.append(f"{frame.f_globals.get('__name__', '?')}.{frame.f_code.co_name}:{trace.tb_lineno}")
                trace = trace.tb_next
            pending.extend(x for x in [getattr(current, "reason", None), getattr(current, "original_error", None),
                                       getattr(current, "__cause__", None), getattr(current, "__context__", None),
                                       *getattr(current, "args", ())] if isinstance(x, BaseException))
        print("iFinD diagnostic:", " -> ".join(details), file=sys.stderr, flush=True)
    if isinstance(error, requests.exceptions.SSLError):
        return "iFinD安全连接证书验证失败，请检查系统时间、代理和证书"
    if isinstance(error, requests.exceptions.ProxyError):
        return "iFinD代理连接失败，请检查代理或VPN设置"
    if isinstance(error, requests.exceptions.ConnectTimeout):
        return "连接iFinD超时，请检查网络或代理"
    if isinstance(error, requests.exceptions.ReadTimeout):
        return "iFinD响应超时，请稍后重试"
    if isinstance(error, requests.exceptions.ConnectionError):
        return "无法连接iFinD，请检查网络、DNS或代理"
    return "iFinD网络请求失败，请检查网络后重试"


def number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def rows(body):
    result = []
    for block in body.get("tables", []):
        table = block.get("table", {})
        if not isinstance(table, dict):
            continue
        length = max((len(v) for v in table.values() if isinstance(v, list)), default=0)
        times = block.get("time", [])
        if isinstance(times, str):
            times = [times]
        for i in range(length):
            row = {k: v[i] if isinstance(v, list) and i < len(v) else v if not isinstance(v, list) else None for k, v in table.items()}
            row["ticker"] = block.get("thscode") or row.get("股票代码") or row.get("thscode")
            row["date"] = times[i] if i < len(times) else row.get("time") or row.get("日期")
            result.append(row)
    return result


class IFind:
    def __init__(self, min_interval=0.35):
        self.lock = threading.Lock()
        self.auth_lock = threading.Lock()
        self.last_at = 0.0
        self.min_interval = min_interval
        self.volume = 0
        self.refreshed_access = ""

    @staticmethod
    def credential(name):
        try:
            return keyring.get_password(SERVICE, "ifind-" + name) or ""
        except keyring.errors.KeyringError:
            raise RuntimeError("尚未获得系统凭据库访问许可。请在钥匙串授权窗口选择允许，或在数据源中重新保存Token。") from None

    @staticmethod
    def save_credentials(refresh="", access=""):
        if refresh.strip():
            keyring.set_password(SERVICE, "ifind-refresh", refresh.strip())
        if access.strip():
            keyring.set_password(SERVICE, "ifind-access", access.strip())

    @staticmethod
    def bundled_credential(name):
        path = assets() / "ifind_credentials.json"
        if not path.is_file():
            return ""
        try:
            credentials = json.loads(path.read_text(encoding="utf-8"))
            value = credentials.get(name, "")
            return value.strip() if isinstance(value, str) else ""
        except (OSError, ValueError, AttributeError):
            raise RuntimeError("内置iFinD凭据无法读取，请在数据源设置中配置") from None

    def token(self, renew=False, invalid=None):
        with self.auth_lock:
            cached = self.refreshed_access or self.credential("access") or self.bundled_credential("access")
            if renew and invalid and cached and cached != invalid:
                return cached
            if not renew and cached:
                return cached
            refresh = self.credential("refresh") or self.bundled_credential("refresh")
            if not refresh:
                raise RuntimeError("需要在数据源中配置有效的Refresh Token")
            try:
                response = requests.post(BASE + "get_access_token", headers={"Content-Type": "application/json", "refresh_token": refresh}, timeout=(10, 30))
            except requests.RequestException as error:
                raise RuntimeError("刷新Token时：" + network_error(error)) from None
            if response.status_code != 200:
                raise RuntimeError(f"Token获取失败（HTTP {response.status_code}），请检查Refresh Token有效期")
            body = response.json()
            token = (body.get("data") or {}).get("access_token")
            if body.get("errorcode") != 0 or not token:
                raise RuntimeError("Refresh Token无效或到期，请在数据源中更新")
            keyring.set_password(SERVICE, "ifind-access", token)
            self.refreshed_access = token
            return token

    def post(self, endpoint, payload):
        renew = False
        invalid = None
        for attempt in range(3):
            token = self.token(renew=renew, invalid=invalid)
            renew = False
            invalid = None
            with self.lock:
                delay = self.min_interval - (time.monotonic() - self.last_at)
                if delay > 0:
                    time.sleep(delay)
                self.last_at = time.monotonic()
            try:
                response = requests.post(BASE + endpoint, headers={"Content-Type": "application/json", "access_token": token, "ifindlang": "cn"}, json=payload, timeout=(10, 45))
            except requests.RequestException as error:
                if attempt < 2:
                    continue
                raise RuntimeError(network_error(error) + "，已保留本地缓存") from None
            if response.status_code in (401, 403) and attempt == 0:
                renew = True
                invalid = token
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < 2:
                    time.sleep(1 + attempt)
                    continue
            if response.status_code != 200:
                raise RuntimeError(f"iFinD请求失败（HTTP {response.status_code}）")
            body = response.json()
            code = body.get("errorcode")
            if code != 0:
                message = str(body.get("errmsg") or "")
                if code == -4001:
                    raise IFindNoData("iFinD未返回数据")
                if attempt == 0 and any(word in message.lower() for word in ["token", "expired", "unauthorized", "令牌", "过期", "鉴权"]):
                    renew = True
                    invalid = token
                    continue
                detail = message if len(message) <= 120 and "signs_" not in message and "token" not in message.lower() else ""
                raise RuntimeError(f"iFinD返回错误 {code}" + (f"：{detail}" if detail else "，请检查权限、额度或数据源状态"))
            with self.lock:
                self.volume += int(body.get("dataVol") or 0)
            return body
        raise RuntimeError("iFinD请求重试失败，已保留本地数据")

    def test(self):
        self.token(renew=bool(self.credential("refresh")))
        body = self.post("smart_stock_picking", {"searchstring": "300308.SZ 所属概念", "searchtype": "stock"})
        found = rows(body)
        return {"status": "连接正常", "rows": len(found), "dataVol": body.get("dataVol", 0)}

    def caps(self, tickers, progress=lambda *args: None, asof=None):
        today = date.fromisoformat(asof) if asof else date.today()
        # Request the current valuation date, using Friday on weekends.
        asof = today
        while asof.weekday() >= 5:
            asof -= timedelta(days=1)
        records = {}
        failures = []
        start_volume = self.volume
        for offset in range(0, len(tickers), 80):
            batch = tickers[offset:offset + 80]
            try:
                body = self.post("basic_data_service", {"codes": ",".join(batch), "indipara": [{"indicator": "ths_free_float_mv_stock", "indiparams": [asof.strftime("%Y%m%d")]}]})
                for row in rows(body):
                    records[row["ticker"]] = {"free_float_mv": number(row.get("ths_free_float_mv_stock")), "date": asof.isoformat()}
            except RuntimeError as error:
                if not records:
                    raise
                failures.append(str(error))
            progress(min(offset + len(batch), len(tickers)), len(tickers))
        return {"date": asof.isoformat(), "records": records, "source": "iFinD / ths_free_float_mv_stock", "unit": "CNY", "fetchedAt": now(), "dataVol": self.volume - start_volume, "failedBatches": len(failures)}

    def concepts(self, ticker):
        result = self.concepts_many([ticker])
        if ticker not in result:
            raise RuntimeError("接口未返回这只股票的概念，未替换原记录")
        return result[ticker]

    def concepts_many(self, tickers):
        tickers = list(dict.fromkeys(tickers))
        if not tickers:
            return {}
        if len(tickers) > 29:
            raise ValueError("概念查询单批最多29只股票")
        body = self.post("smart_stock_picking", {"searchstring": ",".join(tickers) + " 所属概念", "searchtype": "stock"})
        allowed = set(tickers)
        result = {}
        for found in rows(body):
            ticker = found.get("ticker")
            if ticker not in allowed or ticker in result:
                continue
            try:
                result[ticker] = self._concept_record(ticker, found)
            except RuntimeError:
                continue
        return result

    def stock_metadata_many(self, tickers):
        tickers = list(dict.fromkeys(tickers))
        if not tickers:
            return {}
        if len(tickers) > 15:
            raise ValueError("股票信息单批最多15只")
        body = self.post("smart_stock_picking", {"searchstring": ",".join(tickers) + " 所属概念 省份", "searchtype": "stock"})
        found = {}
        for row in rows(body):
            ticker = row.get("ticker")
            if ticker not in tickers or ticker in found:
                continue
            concepts = None
            try:
                concepts = self._concept_record(ticker, row)["allConcepts"]
            except RuntimeError:
                pass
            region = row.get("省份")
            region = region.strip() if isinstance(region, str) and region.strip() else None
            if region and region.upper() in {"-", "--", "—", "NULL", "未知"}:
                region = None
            if concepts is not None or region is not None:
                found[ticker] = {"ticker": ticker, "concepts": concepts, "region": region,
                                 "source": "iFinD", "fetchedAt": now()}
        return found

    @staticmethod
    def _concept_record(ticker, found):
        if not found or "所属概念" not in found:
            raise RuntimeError("接口未返回这只股票的概念，未替换原记录")
        value = found["所属概念"]
        if not isinstance(value, (str, list)):
            raise RuntimeError("概念响应格式不正确，未替换原记录")
        raw = value.replace("；", ";").split(";") if isinstance(value, str) else value
        if not all(isinstance(tag, str) for tag in raw):
            raise RuntimeError("概念响应格式不正确，未替换原记录")
        raw = list(dict.fromkeys(tag.strip() for tag in raw if tag.strip()))
        return {"ticker": ticker, "concepts": [c for c in CONCEPTS if c in raw], "allConcepts": raw, "source": "iFinD", "fetchedAt": now()}

    def daily_closes(self, tickers, session, progress=lambda *args: None):
        end = date.fromisoformat(session)
        found = {}
        tickers = list(dict.fromkeys(tickers))
        for offset in range(0, len(tickers), 80):
            batch = tickers[offset:offset + 80]
            body = self.post("cmd_history_quotation", {"codes": ",".join(batch), "indicators": "close",
                "startdate": (end - timedelta(days=90)).isoformat(), "enddate": session,
                "functionpara": {"Interval": "D", "Fill": "Omit", "CPS": "2", "baseDate": session, "Currency": "RMB"}})
            for row in rows(body):
                if row.get("ticker") in batch and row.get("date"):
                    found.setdefault(row["ticker"], []).append({"date": str(row["date"])[:10], "close": number(row.get("close"))})
            progress(min(offset + len(batch), len(tickers)), len(tickers))
        return found

    def quotes(self, tickers, progress=lambda *args: None):
        found = {}
        for offset in range(0, len(tickers), 200):
            batch = tickers[offset:offset + 200]
            body = self.post("real_time_quotation", {"codes": ",".join(batch), "indicators": "latest,tradeStatus"})
            for row in rows(body):
                if row.get("ticker") in batch:
                    found[row["ticker"]] = {"latest": number(row.get("latest")), "tradeStatus": row.get("tradeStatus"),
                        "time": row.get("date"), "receivedAt": now()}
            progress(min(offset + len(batch), len(tickers)), len(tickers))
        return found

    def daily(self, ticker):
        end = date.today()
        start = end - timedelta(days=650)
        body = self.post("cmd_history_quotation", {"codes": ticker, "indicators": "open,high,low,close,volume,amount", "startdate": start.isoformat(), "enddate": end.isoformat(), "functionpara": {"Interval": "D", "Fill": "Omit", "CPS": "2", "Currency": "RMB"}})
        found = []
        for row in rows(body):
            item = {k: number(row.get(k)) for k in ["open", "high", "low", "close", "volume", "amount"]}
            item["date"] = row["date"]
            if item["date"] and all(item[k] is not None for k in ["open", "high", "low", "close"]):
                found.append(item)
        if not found:
            raise RuntimeError("日线返回为空，保留原缓存")
        return {"ticker": ticker, "bars": sorted(found, key=lambda x: x["date"]), "adjust": "前复权", "source": "iFinD", "fetchedAt": now()}

    def minute(self, ticker, session):
        body = self.post("high_frequency", {"codes": ticker, "indicators": "close,volume", "starttime": session + " 09:30:00", "endtime": session + " 15:00:00", "functionpara": {"Interval": "1", "Fill": "Omit"}})
        bars = [{"date": r["date"], "close": number(r.get("close")), "volume": number(r.get("volume"))} for r in rows(body) if r.get("date") and number(r.get("close")) is not None]
        return {"ticker": ticker, "bars": bars, "source": "iFinD", "fetchedAt": now()}

    def historical_minutes(self, ticker, session):
        body = self.post("high_frequency", {"codes": ticker, "indicators": "open,high,low,close,volume",
            "starttime": session + " 09:30:00", "endtime": session + " 15:00:00",
            "functionpara": {"Interval": "1", "Fill": "Original", "CPS": "no", "Timeformat": "LocalTime",
                             "Limitstart": "09:30:00", "Limitend": "15:00:00"}})
        bars = [{"date": r["date"], **{k: number(r.get(k)) for k in ["open", "high", "low", "close", "volume"]}}
                for r in rows(body) if r.get("date") and number(r.get("close")) is not None]
        return {"ticker": ticker, "bars": bars, "adjust": "不复权", "fill": "Original", "source": "iFinD", "session": session}

    def historical_daily_bars(self, tickers, session, progress=lambda *args: None):
        end = date.fromisoformat(session)
        found = {}
        tickers = list(dict.fromkeys(tickers))
        for offset in range(0, len(tickers), 40):
            batch = tickers[offset:offset + 40]
            body = self.post("cmd_history_quotation", {"codes": ",".join(batch), "indicators": "open,high,low,close,volume,amount",
                "startdate": (end - timedelta(days=650)).isoformat(), "enddate": session,
                "functionpara": {"Interval": "D", "Fill": "Omit", "CPS": "2", "baseDate": session, "Currency": "RMB"}})
            for row in rows(body):
                if row.get("ticker") not in batch or not row.get("date"):
                    continue
                item = {"date": str(row["date"])[:10], **{k: number(row.get(k)) for k in ["open", "high", "low", "close", "volume", "amount"]}}
                if all(item[k] is not None and item[k] > 0 for k in ["open", "high", "low", "close"]):
                    found.setdefault(row["ticker"], []).append(item)
            progress(min(offset + len(batch), len(tickers)), len(tickers))
        return found
