"""Portable industry layout codes, without credentials or market data."""
import base64
import binascii
import json

from foundation import PHASES, modules_for

PREFIX = "IMAP1:"
MAX_CODE_LENGTH = 150_000


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("布局代码包含重复字段")
        result[key] = value
    return result


def export_code(data):
    payload = {"kind": "industry-matrix-layout", "version": 1,
               "sourceDate": data.seed.seed.get("snapshotDate"),
               "phases": data.active_phases(),
               "assignments": dict(sorted(data.state["assignments"].items()))}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return PREFIX + base64.urlsafe_b64encode(raw).decode("ascii")


def parse_code(code, industries):
    code = "".join(code.split())
    if len(code) > MAX_CODE_LENGTH or not code.startswith(PREFIX):
        raise ValueError("布局代码格式不正确或超过长度限制")
    try:
        raw = base64.b64decode(code[len(PREFIX):].encode("ascii"), altchars=b"-_", validate=True)
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, binascii.Error, json.JSONDecodeError) as error:
        raise ValueError("布局代码无法解析，请检查是否复制完整") from error
    if not isinstance(payload, dict) or payload.get("kind") != "industry-matrix-layout" or type(payload.get("version")) is not int or payload["version"] != 1:
        raise ValueError("布局代码版本不受支持")
    phases, assignments = payload.get("phases"), payload.get("assignments")
    if not isinstance(phases, list) or not phases or any(not isinstance(p, str) or p not in PHASES for p in phases) or len(set(phases)) != len(phases):
        raise ValueError("布局代码中的阶段无效")
    if not isinstance(assignments, dict) or len(assignments) > len(industries):
        raise ValueError("布局代码中的行业列表无效")
    allowed = {key for key, _, _ in modules_for(phases)}
    if any(not isinstance(sid, str) or sid not in industries for sid in assignments):
        raise ValueError("布局代码包含当前行业池不存在的行业，请核对行业数据版本")
    if any(not isinstance(module, str) or module not in allowed for module in assignments.values()):
        raise ValueError("布局代码包含不存在或未启用的分类区域")
    source_date = payload.get("sourceDate")
    if source_date is not None and (not isinstance(source_date, str) or len(source_date) > 32):
        raise ValueError("布局代码中的行业快照日期无效")
    return {"phases": [p for p in PHASES if p in phases], "assignments": assignments, "sourceDate": source_date}
