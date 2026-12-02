"""One-time read-only migration of V2 foundation into an independent V3 profile."""
from pathlib import Path

from core import assets, read_json, write_json
from foundation import DEFAULT_PHASES, MODULE_IDS, PHASES


def initialize_v3(root, old_root):
    root, old_root = Path(root), Path(old_root)
    marker = root / "v3_initialized.json"
    if marker.exists():
        return
    root.mkdir(parents=True, exist_ok=True)
    destination = root / "foundation.json"
    if not destination.exists() and (old_root / "foundation.json").exists():
        state = read_json(old_root / "foundation.json")
        seed = read_json(assets() / "seed.json")
        if seed is None:
            from demo_seed import make_demo_seed
            seed = make_demo_seed()
        industries = {item["id"] for item in seed["industries"]}
        if not isinstance(state, dict) or not isinstance(state.get("assignments"), dict):
            raise ValueError("旧版布局格式不正确，未覆盖旧数据")
        phases = state.get("activePhases", list(DEFAULT_PHASES))
        if not isinstance(phases, list) or not phases or any(p not in PHASES for p in phases):
            raise ValueError("旧版阶段设置无效，未覆盖旧数据")
        if any(sid not in industries or module not in MODULE_IDS for sid, module in state["assignments"].items()):
            raise ValueError("旧版行业或区域无法识别，未覆盖旧数据")
        old_snapshot = old_root / "cap_snapshot.json"
        if old_snapshot.exists():
            snapshot = read_json(old_snapshot)
            if isinstance(snapshot, dict) and snapshot.get("field") == "free_float_mv" and isinstance(snapshot.get("records"), dict):
                write_json(root / "cap_snapshot.json", snapshot)
        write_json(destination, state)
    if not destination.exists() and (assets() / "default-layout.txt").exists():
        from foundation import Foundation
        from filter_transfer import parse_v3
        foundation = Foundation(root)
        layout = parse_v3((assets() / "default-layout.txt").read_text(encoding="utf-8"), foundation.industries)
        foundation.import_layout(layout)
    write_json(marker, {"version": 1})
