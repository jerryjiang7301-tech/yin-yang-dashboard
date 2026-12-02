"""Independent per-block audit over the stock universe; does not alter user layouts."""
import argparse
import csv
import hashlib
import json
import math
import os
import tempfile
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from core import read_json, write_json
from filter_data import load_snapshot
from filter_engine import RULES, evaluate_rule
from filter_transfer import parse_v3
from foundation import Foundation
from provider import IFind

NODES = [{"kind": "exclude_st", "params": {}}, {"kind": "exclude_bj", "params": {}},
         {"kind": "exclude_suspended", "params": {}}, {"kind": "price_ma", "params": {"period": 20}}]


def reference(node, record, asof):
    """Separate implementation checks calculations, not independent market data."""
    kind = node["kind"]
    if kind == "exclude_bj":
        ticker = str(record.get("ticker") or "").upper()
        return "未通过" if ticker.endswith(".BJ") else "通过" if ticker.endswith((".SH", ".SZ")) else "待核验"
    if kind == "exclude_st":
        st = record.get("is_st")
        return "待核验" if type(st) is not bool else "未通过" if st else "通过"
    if kind == "exclude_suspended":
        quote = record.get("quote") or {}
        if str(quote.get("time") or "")[:10] != asof:
            return "待核验"
        status = str(quote.get("tradeStatus") or "").strip()
        if status in {"停牌", "全天停牌", "临时停牌"}:
            return "未通过"
        return "通过" if status in {"交易", "正常交易", "正常", "交易中", "连续竞价", "收盘", "闭市"} else "待核验"
    clean = {}
    for row in record.get("history") or []:
        try:
            day = str(row["date"])[:10]
            date.fromisoformat(day)
            close = Decimal(str(row["close"]))
            if day > asof or not close.is_finite() or close <= 0:
                continue
            if day in clean and clean[day] != close:
                return "待核验"
            clean[day] = close
        except (KeyError, ValueError, InvalidOperation, TypeError):
            continue
    days = sorted(clean)
    period = node["params"]["period"]
    if len(days) < period or days[-1] != asof:
        return "待核验"
    selected = [clean[day] for day in days[-period:]]
    return "通过" if selected[-1] * period > sum(selected) else "未通过"


def audit_batch(stocks, records, asof):
    output = []
    for stock in stocks:
        record = {**records.get(stock["ticker"], {}), "ticker": stock["ticker"]}
        for node in NODES:
            actual, reason = evaluate_rule(node, record, asof)
            expected = reference(node, record, asof)
            output.append({"ticker": stock["ticker"], "name": stock["name"], "kind": node["kind"],
                           "status": actual, "reference": expected, "matches": actual == expected, "reason": reason})
    return output


def write_report(out, metadata, parts):
    results = [row for part in parts for row in part["results"]]
    counts = {node["kind"]: Counter() for node in NODES}
    non_st = {row["ticker"] for row in results if row["kind"] == "exclude_st" and row["status"] == "通过"}
    after_st = {node["kind"]: Counter() for node in NODES}
    for row in results:
        counts[row["kind"]][row["status"]] += 1
        if row["ticker"] in non_st:
            after_st[row["kind"]][row["status"]] += 1
        if not row["matches"]:
            counts[row["kind"]]["不一致"] += 1
            if row["ticker"] in non_st:
                after_st[row["kind"]]["不一致"] += 1
    summary = {**metadata, "tested": len(results) // len(NODES),
               "dataVol": sum(part["dataVol"] for part in parts),
               "failedBatches": sum(bool(part["warnings"]) for part in parts),
               "rules": {key: dict(value) for key, value in counts.items()},
               "nonSTConfirmed": len(non_st),
               "afterST": {key: dict(value) for key, value in after_st.items()},
               "limitations": ["比较同一iFinD输入的两套计算，不代表独立行情源验证。",
                               "ST使用当前简称，不是历史ST状态；报价日期不符时待核验。",
                               "逐项全库测试不代表所有区域的串联结果；ST后统计暂不包含ST状态待核验者。",
                               "日线为截止日收盘筛选，不代表盘中实时结果。"]}
    write_json(out / "summary.json", summary)
    path = out / "results.csv"
    fd, temp = tempfile.mkstemp(prefix="audit-", suffix=".csv", dir=out)
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=["ticker", "name", "kind", "status", "reference", "matches", "reason"])
            writer.writeheader()
            writer.writerows(results)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return summary


def run(layout_path, out, asof, limit=0, retry_names=False, progress=None):
    date.fromisoformat(asof)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="matrix-audit-layout-") as tmp:
        foundation = Foundation(tmp)
        stocks = sorted(foundation.stocks.values(), key=lambda stock: stock["ticker"])
        if limit:
            stocks = stocks[:limit]
        digest = hashlib.sha256("\n".join(s["ticker"] for s in stocks).encode()).hexdigest()
        manifest = out / "manifest.json"
        if layout_path.exists():
            code = layout_path.read_text(encoding="utf-8")
            layout = parse_v3(code, foundation.industries)
            plans = layout.get("filterPlansV3", {}).get("plans", {})
            allowed = {node["kind"]: node["params"] for node in NODES}
            unsupported = {node["kind"] for nodes in plans.values() for node in nodes
                           if node["kind"] not in allowed or node.get("params") != allowed.get(node["kind"]) or node.get("expression")}
            if not plans or unsupported:
                raise ValueError("当前独立测试仅支持默认ST、北交所、停牌及MA20规则；其他参数或自定义条件需先补充测试：" + ", ".join(sorted(unsupported)))
            metadata = {"date": asof, "universe": len(stocks), "stockUniverseSha256": digest,
                        "layoutSha256": hashlib.sha256(code.encode()).hexdigest(),
                        "layoutIndustries": len(layout["assignments"]),
                        "layoutPlans": len(layout.get("filterPlansV3", {}).get("plans", {}))}
        elif retry_names and manifest.exists():
            metadata = read_json(manifest)
            if metadata.get("date") != asof or metadata.get("universe") != len(stocks) or metadata.get("stockUniverseSha256") != digest:
                raise ValueError("续测股票池或日期与原测试不一致")
        else:
            raise FileNotFoundError("布局文件不可用，无法开始新的测试")
        if manifest.exists() and read_json(manifest) != metadata:
            raise ValueError("已有测试目录与本次股票池、日期或布局不同，不能混合续跑")
        write_json(manifest, metadata)
        client, parts = IFind(), []
        for offset in range(0, len(stocks), 40):
            batch = stocks[offset:offset + 40]
            part_path = out / f"batch-{offset // 40:04d}.json"
            if part_path.exists():
                part = read_json(part_path)
                if part.get("tickers") != [s["ticker"] for s in batch] or len(part.get("results", [])) != len(batch) * len(NODES):
                    raise ValueError("测试批次缓存不完整，停止续跑")
                if retry_names and any(w.startswith("names ") for w in part.get("warnings", [])):
                    before = client.volume
                    snapshot = load_snapshot(batch, [NODES[0]], asof, client=client)
                    part["dataVol"] += client.volume - before
                    if not snapshot["warnings"]:
                        updated = {row["ticker"]: row for row in audit_batch(batch, snapshot["records"], asof)
                                   if row["kind"] == "exclude_st"}
                        part["results"] = [updated[row["ticker"]] if row["kind"] == "exclude_st" else row
                                           for row in part["results"]]
                        part["warnings"] = [warning for warning in part["warnings"] if not warning.startswith("names ")]
                    write_json(part_path, part)
            else:
                before = client.volume
                snapshot = load_snapshot(batch, NODES, asof, client=client)
                part = {"tickers": [s["ticker"] for s in batch], "results": audit_batch(batch, snapshot["records"], asof),
                        "warnings": snapshot["warnings"], "dataVol": client.volume - before}
                write_json(part_path, part)
            parts.append(part)
            tested = min(offset + len(batch), len(stocks))
            total_volume = sum(item["dataVol"] for item in parts)
            failed = sum(bool(item["warnings"]) for item in parts)
            if len(parts) % 10 == 0 or tested == len(stocks):
                write_report(out, metadata, parts)
            if progress:
                progress(tested, len(stocks))
            print(f"{tested}/{len(stocks)} 股票，dataVol {total_volume}，异常批次 {failed}", flush=True)
            if len(part["warnings"]) >= 3 and all(row["status"] == "待核验" for row in part["results"] if row["kind"] != "exclude_bj"):
                raise RuntimeError("数据接口连续不可用，已停止并保留进度")
        return write_report(out, metadata, parts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("layout", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--date", required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--retry-names", action="store_true")
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("limit must be nonnegative")
    print(json.dumps(run(args.layout, args.out, args.date, args.limit, args.retry_names), ensure_ascii=False, indent=2))
