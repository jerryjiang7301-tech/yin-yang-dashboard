"""Full per-stock concepts, distinct from the legacy five-tag view."""
from core import assets, read_json


def concept_snapshot(store, ticker):
    path = store.root / "concepts" / (ticker + ".json")
    if not path.exists():
        path = assets() / "concepts" / (ticker + ".json")
    if not path.exists():
        return {"text": "尚未获取", "tags": None, "tooltip": "尚未取得该股票的概念数据"}
    try:
        data = read_json(path)
        if not isinstance(data, dict) or data.get("ticker") != ticker:
            raise ValueError("Invalid concept cache")
        if "allConcepts" not in data:
            return {"text": "数据不完整", "tags": None, "tooltip": "旧缓存仅含部分概念，将重新获取完整数据"}
        values = data["allConcepts"]
        if not isinstance(values, list) or not all(isinstance(tag, str) for tag in values):
            raise ValueError("Invalid concept cache")
        tags = list(dict.fromkeys(tag.strip() for tag in values if tag.strip()))
        text = "、".join(tags[:2]) if tags else "暂无概念"
        full_text = "、".join(tags) if tags else "暂无概念"
        return {"text": text, "tags": tags,
                "tooltip": f"{full_text}\n来源：{data.get('source') or '未注明'} · 获取时间：{data.get('fetchedAt') or '未注明'}"}
    except (OSError, ValueError, TypeError, AttributeError):
        return {"text": "概念缓存异常", "tags": None, "tooltip": "概念缓存异常，需要重新获取"}
