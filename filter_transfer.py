"""V3 portable layout and filter plans, preserving IMAP1 imports."""
import base64
import binascii
import copy
import json

from filter_store import FilterStore
from layout_transfer import _unique_object, export_code, parse_code

PREFIX = "IMAP2:"
LIMIT = 1_000_000


def export_v3(data):
    filters = copy.deepcopy(FilterStore(data).state)
    payload = {"kind": "industry-matrix-v3", "version": 2, "layout": export_code(data), "filters": filters}
    return PREFIX + base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).decode("ascii")


def parse_v3(code, industries):
    code = "".join(code.split())
    if code.startswith("IMAP1:"):
        return parse_code(code, industries)
    if not code.startswith(PREFIX) or len(code) > LIMIT:
        raise ValueError("布局代码格式不正确或超过长度限制")
    try:
        data = json.loads(base64.b64decode(code[len(PREFIX):].encode("ascii"), altchars=b"-_", validate=True).decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, binascii.Error, json.JSONDecodeError) as error:
        raise ValueError("布局代码无法解析，请检查是否复制完整") from error
    if not isinstance(data, dict) or data.get("kind") != "industry-matrix-v3" or type(data.get("version")) is not int or data["version"] != 2 or not isinstance(data.get("layout"), str):
        raise ValueError("布局代码版本不受支持")
    layout = parse_code(data["layout"], industries)
    filters = data.get("filters")
    FilterStore.validate_state(filters)
    layout["filterPlansV3"] = copy.deepcopy(filters)
    return layout
