"""Independent, explicitly assigned V2 classification and market-cap split."""
import math
import time
import copy
from pathlib import Path

from core import Store, read_json, write_json

THRESHOLD = 50_000_000_000
PHASES = ("过去", "现在", "未来")
DEFAULT_PHASES = ("过去", "现在")
ZONES = (("upstream", "上游"), ("midstream", "中游"), ("downstream", "下游"), ("process", "设备工艺"))
COMMON_MODULES = [("energy", "刚需能源", "政策实"), ("risk_real", "避险实", "避险实"),
                  ("policy_virtual", "政策虚", "政策虚"), ("risk_virtual", "避险虚", "避险虚")]


def modules_for(phases):
    return [(f"{phase}/{zone}", f"{phase} · {label}", "政策实")
            for phase in PHASES if phase in phases for zone, label in ZONES] + COMMON_MODULES


MODULES = modules_for(DEFAULT_PHASES)
MODULE_IDS = {key for key, _, _ in modules_for(PHASES)}


class Foundation:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.seed = Store(self.root / "seed_context")
        self.industries = self.seed.industries
        self.stocks = self.seed.stocks
        self.path = self.root / "foundation.json"
        self.market_path = self.root / "cap_snapshot.json"
        self.state = read_json(self.path, {"schema": 1, "assignments": {}})
        if not isinstance(self.state, dict) or not isinstance(self.state.get("assignments"), dict):
            raise ValueError("V2分类文件格式错误，未修改原文件")
        phases = self.state.get("activePhases", list(DEFAULT_PHASES))
        if not isinstance(phases, list) or not phases or any(phase not in PHASES for phase in phases):
            raise ValueError("阶段设置无效，未修改原文件")
        for sid, module in self.state["assignments"].items():
            if sid not in self.industries or module not in MODULE_IDS:
                raise ValueError("V2分类包含未知行业或模块，未修改原文件")
        self.snapshot = read_json(self.market_path, {})

    def assign(self, industry_id, module):
        self.assign_many([industry_id], module)

    def unassign(self, industry_id):
        self.assign_many([industry_id], "pool")

    def assign_many(self, industry_ids, module):
        ids = list(dict.fromkeys(industry_ids))
        if (module != "pool" and module not in {key for key, _, _ in self.modules()}) or any(sid not in self.industries for sid in ids):
            raise ValueError("未知行业或模块")
        if not ids:
            return
        updated = {**self.state, "assignments": dict(self.state["assignments"])}
        for sid in ids:
            if module == "pool":
                updated["assignments"].pop(sid, None)
            else:
                updated["assignments"][sid] = module
        write_json(self.path, updated)
        self.state = updated

    def restore_assignments(self, assignments):
        allowed = {key for key, _, _ in self.modules()}
        if not isinstance(assignments, dict) or any(sid not in self.industries or module not in allowed for sid, module in assignments.items()):
            raise ValueError("撤回记录与当前阶段不兼容")
        updated = {**self.state, "assignments": dict(assignments)}
        write_json(self.path, updated)
        self.state = updated

    def active_phases(self):
        selected = self.state.get("activePhases", DEFAULT_PHASES)
        return [phase for phase in PHASES if phase in selected]

    def modules(self):
        return modules_for(self.active_phases())

    def set_active_phases(self, phases):
        if not phases or any(phase not in PHASES for phase in phases):
            raise ValueError("至少选择一个有效阶段")
        selected = [phase for phase in PHASES if phase in phases]
        assignments = {sid: module for sid, module in self.state["assignments"].items()
                       if "/" not in module or module.split("/", 1)[0] in selected}
        updated = {**self.state, "activePhases": selected, "assignments": assignments}
        write_json(self.path, updated)
        self.state = updated

    def import_layout(self, layout):
        phases = layout.get("phases")
        assignments = layout.get("assignments")
        if not isinstance(phases, list) or not phases or any(phase not in PHASES for phase in phases):
            raise ValueError("导入阶段无效")
        allowed = {key for key, _, _ in modules_for(phases)}
        if not isinstance(assignments, dict) or any(sid not in self.industries or module not in allowed for sid, module in assignments.items()):
            raise ValueError("导入行业或区域无效")
        updated = {**self.state, "activePhases": layout["phases"], "assignments": dict(layout["assignments"])}
        if "filterPlansV3" in layout:
            from filter_store import FilterStore
            FilterStore.validate_state(layout["filterPlansV3"])
            updated["filterPlansV3"] = copy.deepcopy(layout["filterPlansV3"])
        backup = self.root / "backups" / f"foundation-before-import-{time.time_ns()}.json"
        write_json(backup, self.state)
        write_json(self.path, updated)
        self.state = updated

    def universe(self):
        active = {key for key, _, _ in self.modules()}
        return [stock for stock in self.stocks.values() if self.state["assignments"].get(stock["industry_id"]) in active]

    def replace_snapshot(self, result, requested):
        if not result.get("date") or not isinstance(result.get("records"), dict):
            raise ValueError("iFinD响应不完整，保留上次拆分结果")
        requested = set(requested)
        records = {}
        for ticker, item in result["records"].items():
            if ticker not in requested or not isinstance(item, dict):
                continue
            try:
                value = float(item.get("free_float_mv"))
            except (ValueError, TypeError):
                continue
            if math.isfinite(value) and value > 0 and item.get("date") == result["date"]:
                records[ticker] = value
        if not records:
            raise ValueError("接口未返回有效市值，保留上次拆分结果")
        self.snapshot = {"field": "free_float_mv", "requestedDate": result["date"],
                         "fetchedAt": result.get("fetchedAt"), "source": result.get("source"),
                         "records": records, "requested": sorted(requested),
                         "failedBatches": result.get("failedBatches", 0), "dataVol": result.get("dataVol", 0)}
        write_json(self.market_path, self.snapshot)

    def split(self):
        groups = {module: {"阳盘": [], "阴盘": [], "待核验": []} for module, _, _ in self.modules()}
        records = self.snapshot.get("records", {}) if self.snapshot.get("field") == "free_float_mv" else {}
        for stock in self.universe():
            module = self.state["assignments"][stock["industry_id"]]
            value = records.get(stock["ticker"])
            try:
                value = float(value)
            except (TypeError, ValueError):
                value = None
            branch = "待核验" if value is None or not math.isfinite(value) or value <= 0 else "阳盘" if value >= THRESHOLD else "阴盘"
            groups[module][branch].append((stock, value))
        return groups

    def structure(self, groups=None):
        groups = self.split() if groups is None else groups
        values = [{"id": key, "name": name, "block": block,
                   "yang": len(groups[key]["阳盘"]), "yin": len(groups[key]["阴盘"]),
                   "pending": len(groups[key]["待核验"]),
                   "industries": sum(assigned == key for assigned in self.state["assignments"].values())}
                  for key, name, block in self.modules()]
        total = sum(len(groups[key][branch]) for key, _, _ in self.modules() for branch in ("阳盘", "阴盘", "待核验"))
        pending = sum(x["pending"] for x in values)
        covered = total - pending
        industries = sum(item["industries"] for item in values)
        phase = "unassigned" if not industries else "no_stocks" if not total else "not_split" if not covered else "partial" if pending else "complete"
        return {"phase": phase, "modules": values, "phases": self.active_phases(), "industries": industries, "stocks": total,
                "covered": covered, "pending": pending, "requestedDate": self.snapshot.get("requestedDate"),
                "fetchedAt": self.snapshot.get("fetchedAt"), "failedBatches": self.snapshot.get("failedBatches", 0)}
