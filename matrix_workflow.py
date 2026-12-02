"""Explicit, dependency-aware matrix confirmations for a local profile."""
import hashlib
import json
from pathlib import Path

from core import read_json, write_json
from filter_engine import RULES
from filter_store import FilterStore
from foundation import THRESHOLD


def digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class Workflow:
    def __init__(self, foundation):
        self.foundation = foundation
        self.path = Path(foundation.root) / "workflow-confirmations.json"
        self.confirmed = read_json(self.path, {"version": 1, "steps": {}})
        if not isinstance(self.confirmed, dict) or self.confirmed.get("version") != 1 or not isinstance(self.confirmed.get("steps"), dict):
            raise ValueError("流程确认文件格式异常，未覆盖原文件")
        if any(key not in {"1", "2", "3"} or not isinstance(value, str) for key, value in self.confirmed["steps"].items()):
            raise ValueError("流程确认文件内容异常，未覆盖原文件")

    def save(self, steps):
        value = {"version": 1, "steps": dict(steps)}
        write_json(self.path, value)
        self.confirmed = value

    def reset(self):
        self.save({})

    def classification_fingerprint(self):
        f = self.foundation
        stocks = sorted((stock["ticker"], stock["industry_id"]) for stock in f.universe())
        return digest({"phases": f.active_phases(), "assignments": f.state["assignments"], "stocks": stocks})

    def foundation_fingerprint(self):
        return digest({"classification": self.classification_fingerprint(), "snapshot": self.foundation.snapshot, "threshold": THRESHOLD})

    def occupied_scopes(self):
        groups = self.foundation.split()
        return [(FilterStore.scope(plane, module), len(groups[module][plane]))
                for module, _name, _block in self.foundation.modules()
                for plane in ("阳盘", "阴盘") if groups[module][plane]]

    def filters_fingerprint(self):
        store = FilterStore(self.foundation)
        plans = {scope: store.nodes(scope) for scope, _ in self.occupied_scopes()}
        aesthetics = {scope: store.aesthetic_nodes(scope) for scope, _ in self.occupied_scopes() if store.aesthetic_nodes(scope)}
        value = {"foundation": self.foundation_fingerprint(), "plans": plans}
        if aesthetics:
            value["aestheticPlans"] = aesthetics
        return digest(value)

    def check_classification(self):
        count = len(self.foundation.state["assignments"])
        stocks = len(self.foundation.universe())
        if not count or not stocks:
            raise ValueError("请先至少分类一个包含股票的三级行业。")
        return {"industries": count, "stocks": stocks, "unassigned": len(self.foundation.industries) - count}

    def check_foundation(self):
        self.check_classification()
        snapshot = self.foundation.snapshot
        groups = self.foundation.split()
        pending = sum(len(group["待核验"]) for group in groups.values())
        total = len(self.foundation.universe())
        if snapshot.get("field") != "free_float_mv" or not snapshot.get("requestedDate") or not snapshot.get("records"):
            raise ValueError("请先获取自由流通市值并生成阴阳底盘。")
        if snapshot.get("failedBatches", 0):
            raise ValueError("市值请求存在失败批次，请重新获取。")
        if pending:
            raise ValueError(f"还有 {pending} 只股票的自由流通市值待核验，暂不能确认底盘。")
        return {"stocks": total, "date": snapshot["requestedDate"]}

    def check_filters(self):
        self.check_foundation()
        store = FilterStore(self.foundation)
        scopes = self.occupied_scopes()
        if not scopes:
            raise ValueError("底盘中没有可配置的阴阳区域。")
        missing, undefined = [], []
        for scope, _count in scopes:
            nodes = store.nodes(scope)
            if not nodes:
                missing.append(scope)
            elif any((RULES[node["kind"]].get("pending") or (node["kind"] == "volume_surge" and not node["params"])) and not node.get("expression") for node in nodes):
                undefined.append(scope)
        if missing or undefined:
            details = []
            names = {FilterStore.scope(plane, module): f"{plane} · {block} · {name}"
                     for module, name, block in self.foundation.modules() for plane in ("阳盘", "阴盘")}
            if missing:
                details.append(f"{len(missing)} 个有股票的区域尚未配置筛选：" + "、".join(names[x] for x in missing[:3]))
            if undefined:
                details.append(f"{len(undefined)} 个区域含待定义条件：" + "、".join(names[x] for x in undefined[:3]))
            raise ValueError("；".join(details) + "。")
        return {"regions": len(scopes), "stocks": sum(count for _, count in scopes)}

    def synchronize(self):
        steps = dict(self.confirmed["steps"])
        previous = dict(steps)
        try:
            if steps.get("1"):
                self.check_classification()
                if steps["1"] != self.classification_fingerprint():
                    steps = {}
            else:
                steps = {}
            if steps.get("2"):
                self.check_foundation()
                if steps["2"] != self.foundation_fingerprint():
                    steps.pop("2", None)
                    steps.pop("3", None)
            else:
                steps.pop("3", None)
            if steps.get("3"):
                self.check_filters()
                if steps["3"] != self.filters_fingerprint():
                    steps.pop("3", None)
        except (ValueError, TypeError, KeyError):
            # Drop the failing confirmation and every dependent confirmation.
            if not steps.get("1") or steps.get("1") != self.classification_fingerprint():
                steps = {}
            else:
                try:
                    self.check_foundation()
                except (ValueError, TypeError, KeyError):
                    steps.pop("2", None)
                    steps.pop("3", None)
                else:
                    steps.pop("3", None)
        if steps != previous:
            self.save(steps)
        return tuple(str(i) in steps for i in range(1, 4))

    def confirm(self, step):
        statuses = self.synchronize()
        steps = dict(self.confirmed["steps"])
        if step == 1:
            info = self.check_classification()
            value = self.classification_fingerprint()
        elif step == 2:
            if not statuses[0]:
                raise ValueError("请先确认三级行业分类。")
            info = self.check_foundation()
            value = self.foundation_fingerprint()
        elif step == 3:
            if not statuses[1]:
                raise ValueError("请先确认阴阳底盘。")
            info = self.check_filters()
            value = self.filters_fingerprint()
        else:
            raise ValueError("未知流程步骤")
        if steps.get(str(step)) != value:
            for following in range(step + 1, 4):
                steps.pop(str(following), None)
            steps[str(step)] = value
            self.save(steps)
        return info
