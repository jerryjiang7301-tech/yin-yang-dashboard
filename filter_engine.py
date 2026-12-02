"""Explainable, three-state sequential filters; missing data never passes."""
import ast
import math
from datetime import date
from decimal import Decimal, InvalidOperation
from volume_activity import activity_result, activity_status, activity_explanation

RULES = {
    "exclude_st": {"name": "去除ST", "description": "按iFinD当前股票简称识别ST / *ST；不是历史风险状态。", "params": {}},
    "exclude_bj": {"name": "去除北交所", "description": "按证券代码交易所后缀判断；未知后缀待核验。", "params": {}},
    "exclude_suspended": {"name": "去除停牌", "description": "使用所选交易日的iFinD交易状态；未知状态待核验。", "params": {}},
    "price_ma": {"name": "价格过MA20", "description": "实盘最新价严格大于盘中MA：此前N-1个交易日的前复权收盘价与当前价的均值。相等不通过；回放使用当时价格。", "params": {"period": 20}},
    "turnover": {"name": "成交额", "description": "当日累计成交额严格大于设定值（亿元）才通过；行情缺失时待核验。回放按当时累计成交额计算。", "params": {"min_yi": 1.0}},
    "volume_activity": {"name": "起量", "description": "近N个交易日内，倍量≥前日的设定倍数，或基准日后连续3日逐日增量。每个基准日计1套；其后历史成交量最多1日低于基准，今天不计违规。各套基准日之后至当日均满足MA250持续条件（历史最多1天未过线、当日豁免、区间至少3日），统一奖励1分。", "params": {"lookback": 60, "multiple": 1.8, "min_score": 1}},
    "volume_surge": {"name": "旧版起量 · 试验", "description": "旧版1.5倍日均量规则；保留原方案，不自动替换为新评分。", "params": {"period": 5}, "hidden": True},
    "volume_ma250": {"name": "旧版起量过MA250", "description": "旧积木保留；请改用统一起量评分。", "params": {}, "pending": True, "hidden": True},
    "earnings": {"name": "EPS及扣非净利润", "description": "排除条件及财报口径尚未确认。", "params": {}, "pending": True},
    "no_limit_down": {"name": "没有跌停", "description": "跌停判定口径尚未确认。", "params": {}, "pending": True},
    "beat_index": {"name": "强于指数", "description": "基准指数与比较周期尚未确认。", "params": {}, "pending": True},
}

EXPRESSIONS = {"exclude_st": "non_st", "exclude_bj": "non_bj", "exclude_suspended": "trading", "price_ma": "price > ma", "turnover": "amount_yi > min_yi", "volume_surge": "volume > vol_ma * 1.5", "volume_activity": "activity_score >= min_score"}
EXPRESSION_NAMES = {"non_st", "non_bj", "trading", "price", "ma", "volume", "vol_ma", "activity_score", "min_score", "amount_yi", "min_yi"}


def parse_expression(expression):
    if not isinstance(expression, str) or not expression.strip() or len(expression) > 500:
        raise ValueError("条件表达式不能为空，且不超过500字")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except (SyntaxError, ValueError) as error:
        raise ValueError("条件表达式语法错误") from error
    allowed = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not,
               ast.Compare, ast.Eq, ast.NotEq, ast.Gt, ast.GtE, ast.Lt, ast.LtE,
               ast.Name, ast.Load, ast.Constant, ast.BinOp, ast.Mult)
    parts = list(ast.walk(tree))
    if len(parts) > 80 or any(not isinstance(part, allowed) for part in parts):
        raise ValueError("仅支持字段、数字、乘法、比较及 and/or/not，不支持函数或任意代码")
    if any(isinstance(part, ast.Name) and part.id not in EXPRESSION_NAMES for part in parts):
        raise ValueError("字段仅支持 non_st、non_bj、trading、price、ma、volume、vol_ma、activity_score、min_score、amount_yi、min_yi")
    if any(isinstance(part, ast.Constant) and (type(part.value) not in (int, float, bool) or (type(part.value) is not bool and (abs(part.value) > 1e12 or not math.isfinite(part.value)))) for part in parts):
        raise ValueError("表达式数值无效")
    return tree


def validate_node(node):
    if not isinstance(node, dict) or node.get("kind") not in RULES:
        raise ValueError("未知筛选积木")
    rule = RULES[node["kind"]]
    params = node.get("params", {})
    legacy_surge = node["kind"] == "volume_surge" and params == {}
    if not isinstance(params, dict) or (not legacy_surge and set(params) != set(rule["params"])):
        raise ValueError("筛选参数不完整")
    if node["kind"] in {"price_ma", "volume_surge"} and not legacy_surge and (type(params["period"]) is not int or not 2 <= params["period"] <= 250):
        raise ValueError("均线周期应为2至250")
    if node["kind"] == "volume_activity":
        if type(params["lookback"]) is not int or not 4 <= params["lookback"] <= 250:
            raise ValueError("起量观察窗口应为4至250个交易日")
        if type(params["multiple"]) not in (int, float) or not math.isfinite(params["multiple"]) or not 1 < params["multiple"] <= 10:
            raise ValueError("倍量倍数应大于1且不超过10")
        if type(params["min_score"]) is not int or not 1 <= params["min_score"] <= 250:
            raise ValueError("最低起量分应为1至250")
    if node["kind"] == "turnover":
        value = params["min_yi"]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1000000:
            raise ValueError("成交额门槛应为0至1000000亿元")
    if "expression" in node:
        parse_expression(node["expression"])


def requirements(nodes):
    kinds = set()
    history_fields = set()
    for node in nodes:
        validate_node(node)
        if node.get("expression"):
            names = {part.id for part in ast.walk(parse_expression(node["expression"])) if isinstance(part, ast.Name)}
            kinds.update({"non_st": "exclude_st", "non_bj": "exclude_bj", "trading": "exclude_suspended", "price": "price_ma", "ma": "price_ma", "volume": "volume_surge", "vol_ma": "volume_surge", "activity_score": "volume_activity", "min_score": "volume_activity", "amount_yi": "turnover", "min_yi": "turnover"}[name] for name in names)
        else:
            if node["kind"] != "volume_surge" or node["params"]:
                kinds.add(node["kind"])
        if node["kind"] == "turnover" and not node.get("expression"):
            kinds.add("turnover")
    if "price_ma" in kinds:
        history_fields.add("close")
    if kinds & {"volume_surge", "volume_activity"}:
        history_fields.add("volume")
    if "turnover" in kinds:
        history_fields.add("amount")
    return {"names": "exclude_st" in kinds, "quotes": bool(kinds & {"exclude_suspended", "exclude_st"}),
            "history": bool(history_fields), "history_fields": sorted(history_fields),
            "max_period": max([node["params"].get("lookback", 60)+249 if node["kind"] == "volume_activity" else node["params"].get("period", 20) for node in nodes] or [20]),
            "volume_activity": "volume_activity" in kinds}


def price_average(record, asof, period):
    clean = {}
    for row in record.get("history") or []:
        try:
            day = str(row["date"])[:10]
            date.fromisoformat(day)
            close = Decimal(str(row["close"]))
            if day > asof or not close.is_finite() or close <= 0:
                continue
            if day in clean and clean[day] != close:
                return None, "日线存在冲突"
            clean[day] = close
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
    dates = sorted(clean)
    if len(dates) < period or dates[-1] != asof:
        return None, "截止日或均线日线不足"
    values = [clean[day] for day in dates[-period:]]
    return (values[-1], sum(values) / Decimal(period)), ""


def volume_average(record, asof, period):
    clean = {}
    for row in record.get("history") or []:
        try:
            day = str(row["date"])[:10]
            date.fromisoformat(day)
            value = float(row["volume"])
            if day > asof or not math.isfinite(value) or value < 0:
                continue
            if day in clean and clean[day] != value:
                return None, "成交量日线存在冲突"
            clean[day] = value
        except (KeyError, TypeError, ValueError):
            continue
    days = sorted(clean)
    if len(days) < period + 1 or days[-1] != asof:
        return None, "截止日或此前成交量日线不足"
    previous = [clean[day] for day in days[-period-1:-1]]
    average = sum(previous) / period
    if average <= 0:
        return None, "此前日均成交量为零"
    return (clean[asof], average), ""


def turnover_yi(record, asof):
    quote = record.get("quote") or {}
    amount = quote.get("amount") if str(quote.get("time") or "")[:10] == asof else None
    if amount is None:
        matches = [row.get("amount") for row in record.get("history") or [] if str(row.get("date") or "")[:10] == asof]
        amount = matches[0] if len(matches) == 1 else None
    try:
        amount = Decimal(str(amount))
        if not amount.is_finite() or amount < 0:
            raise ValueError()
    except (InvalidOperation, ValueError, TypeError):
        return None
    return amount / Decimal("100000000")


def evaluate_expression(node, record, asof):
    tree = parse_expression(node["expression"])
    names = {part.id for part in ast.walk(tree) if isinstance(part, ast.Name)}
    values = {}
    if names & {"amount_yi", "min_yi"}:
        if node["kind"] != "turnover":
            return "待核验", "成交额字段只适用于成交额积木"
        actual = turnover_yi(record, asof)
        if actual is None:
            return "待核验", "当日累计成交额缺失"
        values.update(amount_yi=actual, min_yi=Decimal(str(node["params"]["min_yi"])))
    if names & {"activity_score", "min_score"}:
        if node["kind"] != "volume_activity":
            return "待核验", "起量评分字段只适用于起量积木"
        result = activity_result(record, asof, node["params"])
        record["activity"] = result
        if result["score"] is None:
            if node["expression"].strip() == EXPRESSIONS["volume_activity"]:
                return activity_status(result, node["params"]["min_score"]), activity_explanation(result)
            return "待核验", activity_explanation(result)
        values.update(activity_score=result["score"], min_score=node["params"]["min_score"])
    for name, kind in (("non_st", "exclude_st"), ("non_bj", "exclude_bj"), ("trading", "exclude_suspended")):
        if name in names:
            status, reason = evaluate_rule({"kind": kind, "params": {}}, record, asof)
            if status == "待核验":
                return status, reason
            values[name] = status == "通过"
    if names & {"price", "ma"}:
        result, reason = price_average(record, asof, node["params"].get("period", 20))
        if result is None:
            return "待核验", reason
        values["price"], values["ma"] = result
    if names & {"volume", "vol_ma"}:
        result, reason = volume_average(record, asof, node["params"].get("period", 5))
        if result is None:
            return "待核验", reason
        values["volume"], values["vol_ma"] = result

    def calculate(part):
        if isinstance(part, ast.Expression):
            return calculate(part.body)
        if isinstance(part, ast.Name):
            return values[part.id]
        if isinstance(part, ast.Constant):
            return part.value if type(part.value) is bool else Decimal(str(part.value))
        if isinstance(part, ast.BinOp):
            left, right = calculate(part.left), calculate(part.right)
            if type(left) not in (int, float, Decimal) or type(right) not in (int, float, Decimal):
                raise ValueError("乘法需要数字")
            if isinstance(left, Decimal) or isinstance(right, Decimal):
                left, right = Decimal(str(left)), Decimal(str(right))
            result = left * right
            if not math.isfinite(result):
                raise ValueError("计算结果无效")
            return result
        if isinstance(part, ast.UnaryOp):
            value = calculate(part.operand)
            if type(value) is not bool:
                raise ValueError("not 需要布尔条件")
            return not value
        if isinstance(part, ast.BoolOp):
            operands = [calculate(value) for value in part.values]
            if any(type(value) is not bool for value in operands):
                raise ValueError("and/or 需要布尔条件")
            return all(operands) if isinstance(part.op, ast.And) else any(operands)
        if isinstance(part, ast.Compare):
            operands = [calculate(part.left)] + [calculate(value) for value in part.comparators]
            for left, op, right in zip(operands, part.ops, operands[1:]):
                if type(left) is bool or type(right) is bool:
                    if type(left) is not type(right) or not isinstance(op, (ast.Eq, ast.NotEq)):
                        raise ValueError("字段类型不匹配")
                checks = {ast.Eq: lambda: left == right, ast.NotEq: lambda: left != right,
                          ast.Gt: lambda: left > right, ast.GtE: lambda: left >= right,
                          ast.Lt: lambda: left < right, ast.LtE: lambda: left <= right}
                if not checks[type(op)]():
                    return False
            return True
        raise ValueError("表达式无效")
    try:
        result = calculate(tree)
        if type(result) is not bool:
            raise ValueError("表达式结果必须为布尔条件")
    except (ValueError, TypeError, KeyError) as error:
        return "待核验", str(error)
    return ("通过" if result else "未通过"), "自定义条件"


def evaluate_rule(node, record, asof):
    validate_node(node)
    if node.get("expression"):
        return evaluate_expression(node, record, asof)
    kind = node["kind"]
    if kind == "turnover":
        actual = turnover_yi(record, asof)
        if actual is None:
            return "待核验", "当日累计成交额缺失"
        threshold = Decimal(str(node["params"]["min_yi"]))
        return ("通过" if actual > threshold else "未通过"), f"当日累计成交额 {actual:.2f}亿元 / 门槛 {threshold}亿元（严格大于）"
    if kind == "volume_activity":
        result = activity_result(record, asof, node["params"])
        record["activity"] = result
        return activity_status(result, node["params"]["min_score"]), activity_explanation(result)
    if kind == "volume_surge":
        if not node["params"]:
            return "待核验", "旧版待定义积木，请重新添加试验规则"
        result, reason = volume_average(record, asof, node["params"]["period"])
        if result is None:
            return "待核验", reason
        volume, average = result
        status = "通过" if volume > average * 1.5 else "未通过"
        return status, f"成交量 / 前{node['params']['period']}条有效日线均量 = {volume / average:.2f}倍（阈值1.5倍）"
    if RULES[kind].get("pending"):
        return "待核验", "该积木规则尚未确认"
    if kind == "exclude_bj":
        ticker = str(record.get("ticker") or "").upper()
        if ticker.endswith(".BJ"):
            return "未通过", "北交所"
        if ticker.endswith((".SH", ".SZ")):
            return "通过", "非北交所"
        return "待核验", "交易所未知"
    if kind == "exclude_st":
        status = record.get("is_st")
        if type(status) is not bool:
            return "待核验", "缺少可用ST状态"
        return ("未通过", "当前简称带ST") if status else ("通过", "当前简称未带ST")
    if kind == "exclude_suspended":
        quote = record.get("quote") or {}
        stamp = str(quote.get("time") or "")[:10]
        status = str(quote.get("tradeStatus") or "").strip()
        if stamp != asof:
            return "待核验", "交易状态日期不符或缺失"
        if status in {"停牌", "全天停牌", "临时停牌"}:
            return "未通过", status
        if status in {"交易", "正常交易", "正常", "交易中", "连续竞价", "收盘", "闭市"}:
            return "通过", status
        return "待核验", "交易状态未知"
    period = node["params"]["period"]
    result, reason = price_average(record, asof, period)
    if result is None:
        return "待核验", reason
    price, average = result
    return ("通过" if price > average else "未通过"), f"价格 {price:.2f} / MA{period} {average:.2f}"


def run_pipeline(stocks, nodes, records, asof):
    date.fromisoformat(asof)
    for node in nodes:
        validate_node(node)
    states = {s["ticker"]: {"ticker": s["ticker"], "name": s["name"], "status": "通过", "reason": "底盘"} for s in stocks}
    active = list(states)
    stages = []
    for node in nodes:
        count = {"input": len(active), "passed": 0, "failed": 0, "unknown": 0}
        next_active = []
        for ticker in active:
            record = {**records.get(ticker, {}), "ticker": ticker}
            status, reason = evaluate_rule(node, record, asof)
            states[ticker].update(status=status, reason=f"{RULES[node['kind']]['name']}：{reason}")
            if "activity" in record:
                states[ticker].update(activity_score=record["activity"]["score"], activity=record["activity"])
            if status == "通过":
                count["passed"] += 1
                next_active.append(ticker)
            elif status == "未通过":
                count["failed"] += 1
            else:
                count["unknown"] += 1
        count["stocks"] = [dict(value) for value in states.values()]
        stages.append(count)
        active = next_active
    return {"stocks": list(states.values()), "stages": stages, "passed": len(active), "asof": asof}
