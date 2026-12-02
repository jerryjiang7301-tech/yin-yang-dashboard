"""Local industry positions, stock routing, and durable desktop state."""
from __future__ import annotations

import copy
import json
import math
import os
import sys
from datetime import datetime
from pathlib import Path

APP_NAME = "产业矩阵"
SERVICE = "com.jerry.industry-matrix.v1"
THRESHOLD = 50_000_000_000
ZONES = {"upstream": "上游原材料", "midstream": "中游产成品", "downstream": "下游应用", "process": "设备工艺"}
DEFENSE = {"mainlineDefense": "主线防守", "nonCyclical": "非周期", "capitalDefense": "资金防守"}
COMMON = {"essentialEnergy": "刚需能源"}
CONCEPTS = ["共封装光学(CPO)", "F5G概念", "5G", "数据中心(AIDC)", "液冷服务器"]


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def assets():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "assets"


def read_json(path, fallback=None):
    path = Path(path)
    if not path.exists():
        return copy.deepcopy(fallback)
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    os.replace(temp, path)


def blank_state():
    return {"schemaVersion": 3, "marketLayer": "CN", "matrices": [
        {"id": "phase-" + str(i), "name": n, "zones": {k: [] for k in ZONES}}
        for i, n in enumerate(["过去", "现在", "未来"])
    ], "defenseZones": {k: [] for k in DEFENSE}, "sharedZones": {k: [] for k in COMMON}, "blacklist": [],
        "liquidity": "未标记", "updatedAt": None, "history": []}


def normalize_state(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("matrices"), list):
        raise ValueError("地图文件缺少 matrices 数组")
    value = blank_state()
    blacklist = raw.get("blacklist", [])
    if not isinstance(blacklist, list):
        raise ValueError("黑名单格式不正确")
    value["blacklist"] = list(dict.fromkeys(x for x in blacklist if isinstance(x, str)))
    seen = set(value["blacklist"])
    matrices = []
    matrix_ids = set()
    for i, matrix in enumerate(raw["matrices"]):
        if not isinstance(matrix, dict):
            raise ValueError("矩阵格式不正确")
        zones = {}
        for zone in ZONES:
            values = matrix.get("zones", {}).get(zone, [])
            if not isinstance(values, list):
                raise ValueError("区域格式不正确")
            zones[zone] = []
            for item in values:
                if isinstance(item, str) and item not in seen:
                    zones[zone].append(item)
                    seen.add(item)
        mid = str(matrix.get("id") or "phase-" + str(i))
        while mid in matrix_ids:
            mid += "-" + str(i)
        matrix_ids.add(mid)
        matrices.append({"id": mid, "name": str(matrix.get("name") or "矩阵")[:40], "zones": zones})
    if matrices:
        value["matrices"] = matrices
    for zone in DEFENSE:
        values = raw.get("defenseZones", {}).get(zone, [])
        if not isinstance(values, list):
            raise ValueError("防守区域格式不正确")
        for item in values:
            if isinstance(item, str) and item not in seen:
                value["defenseZones"][zone].append(item)
                seen.add(item)
    for zone in COMMON:
        values = raw.get("sharedZones", {}).get(zone, [])
        if not isinstance(values, list):
            raise ValueError("公共区域格式不正确")
        for item in values:
            if isinstance(item, str) and item not in seen:
                value["sharedZones"][zone].append(item)
                seen.add(item)
    if raw.get("liquidity") in ["未标记", "宽松", "中性", "紧缩"]:
        value["liquidity"] = raw["liquidity"]
    value["history"] = raw.get("history", []) if isinstance(raw.get("history"), list) else []
    value["updatedAt"] = raw.get("updatedAt")
    return value


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.seed = read_json(assets() / "seed.json")
        if self.seed is None:
            from demo_seed import make_demo_seed
            self.seed = make_demo_seed()
        self.industries = {x["id"]: x for x in self.seed["industries"]}
        self.stocks = {x["ticker"]: x for x in self.seed["stocks"]}
        self.state = normalize_state(read_json(self.root / "map.json", blank_state()))
        self.market = read_json(self.root / "market.json", read_json(assets() / "market-seed.json", {"date": None, "records": {}, "source": "iFinD"}))
        self.settings = read_json(self.root / "settings.json", {"providers": []})
        self.monitor = read_json(self.root / "ma20" / "current.json", {"records": {}})
        self._concept_cache = {}

    def invalidate_concepts(self, ticker):
        self._concept_cache.pop(ticker, None)

    def concept_snapshot(self, ticker):
        if self.monitor.get("mode") == "replay":
            return {"text": "未纳入历史回放", "tags": [], "tooltip": "没有历史时点概念库，不使用当前概念回填历史行情"}
        if ticker in self._concept_cache:
            return self._concept_cache[ticker]
        path = self.root / "concepts" / (ticker + ".json")
        if not path.exists():
            path = assets() / "concepts" / (ticker + ".json")
        result = {"text": "尚未获取", "tags": [], "tooltip": "可在数据菜单更新所选股票概念；不按行业推测标签"}
        if path.exists():
            try:
                data = read_json(path)
                tags = data.get("allConcepts", data.get("concepts"))
                if data.get("ticker") != ticker or not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                    raise ValueError("Invalid concept cache")
                raw_tags = list(dict.fromkeys(tag.strip() for tag in tags if tag.strip()))
                tags = [tag for tag in CONCEPTS if tag in raw_tags]
                complete = "allConcepts" in data
                text = "、".join(tags) or ("暂无概念" if complete and not raw_tags else "未匹配已选概念")
                scope = "仅显示已确认的五类通信与算力概念，不代表完整概念库"
                result = {"text": text, "tags": tags, "tooltip": f"{text}\n来源：{data.get('source', '未注明')} · 获取时间：{data.get('fetchedAt') or '未注明'}\n{scope}\n概念仅作参考，不参与MA20筛选"}
            except (OSError, ValueError, TypeError, AttributeError):
                result = {"text": "概念缓存异常", "tags": [], "tooltip": "本地概念缓存格式异常，请重新更新，不替换成空概念"}
        self._concept_cache[ticker] = result
        return result

    def save(self):
        self.state["updatedAt"] = now()
        write_json(self.root / "map.json", self.state)

    def positions(self):
        result = {}
        for matrix in self.state["matrices"]:
            for key, ids in matrix["zones"].items():
                for industry_id in ids:
                    result[industry_id] = (matrix["id"], key, matrix["name"] + " / " + ZONES[key])
        for key, ids in self.state["defenseZones"].items():
            for industry_id in ids:
                result[industry_id] = ("defense", key, DEFENSE[key])
        for key, ids in self.state["sharedZones"].items():
            for industry_id in ids:
                result[industry_id] = ("common", key, COMMON[key])
        return result

    def remove(self, industry_id):
        for matrix in self.state["matrices"]:
            for ids in matrix["zones"].values():
                ids[:] = [x for x in ids if x != industry_id]
        for ids in self.state["defenseZones"].values():
            ids[:] = [x for x in ids if x != industry_id]
        for ids in self.state["sharedZones"].values():
            ids[:] = [x for x in ids if x != industry_id]
        self.state["blacklist"] = [x for x in self.state["blacklist"] if x != industry_id]

    def place(self, industry_id, target, zone=None):
        if industry_id not in self.industries:
            raise ValueError("未知行业")
        if target not in ["pool", "blacklist", "defense", "common"] and not any(m["id"] == target for m in self.state["matrices"]):
            raise ValueError("未知矩阵")
        if target == "defense" and zone not in DEFENSE:
            raise ValueError("未知防守区域")
        if target == "common" and zone not in COMMON:
            raise ValueError("未知公共区域")
        if target not in ["pool", "blacklist", "defense", "common"] and zone not in ZONES:
            raise ValueError("未知产业区域")
        before = self.positions().get(industry_id, (None, None, "行业池"))[2]
        self.remove(industry_id)
        if target == "blacklist":
            self.state["blacklist"].append(industry_id)
        elif target == "defense":
            self.state["defenseZones"][zone].append(industry_id)
        elif target == "common":
            self.state["sharedZones"][zone].append(industry_id)
        elif target != "pool":
            matrix = next(m for m in self.state["matrices"] if m["id"] == target)
            matrix["zones"][zone].append(industry_id)
        after = self.positions().get(industry_id, (None, None, "黑名单" if target == "blacklist" else "行业池"))[2]
        self.state["history"].append({"at": now(), "industry": industry_id, "from": before, "to": after})
        self.save()

    def cap(self, ticker):
        raw = self.market.get("records", {}).get(ticker, {}).get("free_float_mv")
        try:
            value = float(raw)
            return value if math.isfinite(value) and value > 0 else None
        except (TypeError, ValueError):
            return None

    def route(self, ticker):
        cap = self.cap(ticker)
        session = self.monitor.get("valuationSession") or self.monitor.get("session")
        if session and self.market.get("records", {}).get(ticker, {}).get("date") != session:
            return "待分流"
        return "待分流" if cap is None else "阳盘" if cap >= THRESHOLD else "阴盘"

    def members(self, only_placed=False, branch=None, industry=None, query=""):
        positions = self.positions()
        blocked = set(self.state["blacklist"])
        replay_tickers = set(self.monitor.get("tickers", [])) if self.monitor.get("mode") == "replay" else None
        result = []
        for stock in self.stocks.values():
            if replay_tickers is not None and stock["ticker"] not in replay_tickers:
                continue
            sid = stock["industry_id"]
            if sid in blocked or (only_placed and sid not in positions) or (industry and sid != industry):
                continue
            if branch and self.route(stock["ticker"]) != branch:
                continue
            if query and query.lower() not in (stock["ticker"] + stock["name"] + stock["level3"]).lower():
                continue
            result.append(stock)
        return result

    def replace_market(self, data):
        if not data.get("date") or not isinstance(data.get("records"), dict):
            raise ValueError("市值响应格式不正确")
        self.market = data
        write_json(self.root / "market.json", data)

    def explanation(self, stock):
        cap = self.cap(stock["ticker"])
        location = self.positions().get(stock["industry_id"], (None, None, "尚未布局"))[2]
        amount = "缺失" if cap is None else f"{cap / 1e8:,.2f}亿元"
        valuation_date = self.market.get("records", {}).get(stock["ticker"], {}).get("date") or self.market.get("date") or "未获取"
        return (f"{stock['level1']} → {stock['level2']} → {stock['level3']}\n"
                f"行业位置：{location}\n自由流通市值：{amount}　取值日期：{valuation_date}\n"
                f"市值组：{'≥500亿元' if self.route(stock['ticker']) == '阳盘' else '＜500亿元' if self.route(stock['ticker']) == '阴盘' else '待核验'}\n"
                f"流动性：{self.state['liquidity']}（人工记录）\n"
                f"行业快照：{self.seed['snapshotDate']}　市值来源：iFinD")
