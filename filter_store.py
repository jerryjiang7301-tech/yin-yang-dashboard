"""Persistent per-plane/per-module filter plans."""
import copy
import uuid
from core import write_json
from filter_engine import RULES, validate_node
from foundation import MODULE_IDS


def template_with_turnover(state):
    """Preserve the supplied template and add one editable threshold per scope."""
    result = copy.deepcopy(state)
    for nodes in result["plans"].values():
        nodes[:] = [node for node in nodes if node["kind"] != "turnover"]
        identifier = "turnover-default-5yi"
        used = {node["id"] for node in nodes}
        while identifier in used:
            identifier += "-1"
        nodes.append({"id": identifier, "kind": "turnover", "params": {"min_yi": 5.0}})
    return result


class FilterStore:
    def __init__(self, foundation):
        self.foundation = foundation
        self.validate_state(self.state)

    @property
    def state(self):
        return self.foundation.state.get("filterPlansV3", {"version": 1, "defaults": {}, "plans": {}})

    @classmethod
    def validate_state(cls, state):
        if not isinstance(state, dict) or state.get("version") != 1 or not isinstance(state.get("plans"), dict) or not isinstance(state.get("defaults"), dict):
            raise ValueError("筛选方案文件格式错误，未修改原文件")
        for kind, params in state["defaults"].items():
            validate_node({"kind": kind, "params": params})
        for scope, nodes in state["plans"].items():
            cls._validate_scope(scope)
            cls._validate_nodes(nodes)
        aesthetic = state.get("aestheticPlans", {})
        if not isinstance(aesthetic, dict):
            raise ValueError("审美方案格式错误")
        for scope, nodes in aesthetic.items():
            cls._validate_scope(scope)
            cls._validate_nodes(nodes)
            for node in nodes:
                points = node.get("points", 1)
                if type(points) is not int or points != 1:
                    raise ValueError("每个审美条件固定加1分")
            if {n["kind"] for n in nodes} & {n["kind"] for n in state["plans"].get(scope, [])}:
                raise ValueError("同一区域同一指标不能同时放在筛选和审美")
            if len({n["kind"] for n in nodes}) != len(nodes) or {n["id"] for n in nodes} & {n["id"] for n in state["plans"].get(scope, [])}:
                raise ValueError("同一区域的审美条件不能重复")

    def commit(self, state):
        self.validate_state(state)
        updated = {**self.foundation.state, "filterPlansV3": copy.deepcopy(state)}
        write_json(self.foundation.path, updated)
        self.foundation.state = updated

    @staticmethod
    def scope(plane, module):
        if plane not in {"阳盘", "阴盘"} or module not in MODULE_IDS:
            raise ValueError("底盘区域无效")
        return plane + "|" + module

    @classmethod
    def _validate_scope(cls, scope):
        parts = scope.split("|", 1) if isinstance(scope, str) else []
        if len(parts) != 2:
            raise ValueError("筛选区域无效")
        cls.scope(parts[0], parts[1])

    @staticmethod
    def _validate_nodes(nodes):
        if not isinstance(nodes, list) or len(nodes) > 50:
            raise ValueError("筛选积木数量无效")
        ids = set()
        for node in nodes:
            validate_node(node)
            identifier = node.get("id")
            if not isinstance(identifier, str) or not identifier or len(identifier) > 64 or identifier in ids:
                raise ValueError("筛选积木标识无效")
            ids.add(identifier)

    def nodes(self, scope):
        self._validate_scope(scope)
        return copy.deepcopy(self.state["plans"].get(scope, []))

    def aesthetic_nodes(self, scope):
        self._validate_scope(scope)
        return copy.deepcopy(self.state.get("aestheticPlans", {}).get(scope, []))

    def params(self, kind):
        if kind not in RULES:
            raise ValueError("未知筛选积木")
        return copy.deepcopy(self.state["defaults"].get(kind, RULES[kind]["params"]))

    def create(self, kind):
        return {"id": uuid.uuid4().hex, "kind": kind, "params": self.params(kind)}

    def save_nodes(self, scope, nodes):
        self._validate_scope(scope)
        self._validate_nodes(nodes)
        state = copy.deepcopy(self.state)
        state["plans"][scope] = copy.deepcopy(nodes)
        self.commit(state)

    def save_both(self, scope, nodes, aesthetic):
        self._validate_scope(scope)
        state = copy.deepcopy(self.state)
        state["plans"][scope] = copy.deepcopy(nodes)
        state.setdefault("aestheticPlans", {})[scope] = copy.deepcopy(aesthetic)
        self.commit(state)

    def save_default(self, kind, params):
        validate_node({"kind": kind, "params": params})
        state = copy.deepcopy(self.state)
        state["defaults"][kind] = copy.deepcopy(params)
        self.commit(state)
