"""盲测专用工具。

它们只依赖 Agent 工具层的基础响应格式，不反向注册自己；
由 `app.agent.tools` 在注册表组装阶段调用 `build_eval_tool_specs()` 接入。
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List

from .scenario import EVAL_TOOL_NAMES


def tool_eval_clock(args: Dict[str, Any]) -> Dict[str, Any]:
    from ..agent.tools import _err, _ok

    as_of = str(args.get("as_of") or "").strip()
    if not as_of:
        return _err("评测模式必须传 as_of，禁止使用真实当前时间")
    return _ok(f"评测基准时间固定为 {as_of}。回答不得引用实时时间或 as_of 之后的信息。",
               {"as_of": as_of}, "eval_clock")


def tool_eval_kline(args: Dict[str, Any]) -> Dict[str, Any]:
    from ..agent.tools import _err, _f, _ok, _sum_kline
    from ..services.stock_service import stock_service

    code = str(args.get("code") or "").strip()
    as_of = str(args.get("as_of") or "").strip()
    if not code:
        return _err("缺少参数 code")
    if not as_of:
        return _err("评测模式必须传 as_of，禁止读取 as_of 之后的 K 线")
    days = int(_f(args.get("days")) or 120)
    days = max(20, min(days, 280))
    try:
        end_date = datetime.date.fromisoformat(as_of[:10])
    except ValueError:
        return _err("as_of 必须是 YYYY-MM-DD")
    start_date = end_date - datetime.timedelta(days=int(days * 1.7) + 20)
    bars = stock_service.get_k_line_data(
        code, start_date.isoformat(), end_date.isoformat(), "d", caller="agent_eval"
    )
    # shortcut: 只按日期截断 K 线；财报修订/分红调整等仍可能含事后信息，正式评测要换 point-in-time 快照。
    bars = [b for b in bars or [] if str(b.get("date") or "")[:10] <= end_date.isoformat()]
    if not bars:
        return _err(f"取不到 {code} 截至 {as_of} 的 K 线", "kline")
    summary = _sum_kline(code, bars[-days:])
    summary["text"] = f"[评测 as_of={as_of}] " + summary["text"]
    return _ok(summary["text"], summary["data"], "eval_kline")


def build_eval_tool_specs() -> List[Any]:
    """延迟构造 ToolSpec，避免 `agent.tools ↔ evaluation.tools` 循环导入。"""
    from ..agent.tools import ToolSpec

    return [
        ToolSpec(
            EVAL_TOOL_NAMES[0], "评测",
            "盲测固定时钟：返回评测基准时间 as_of；必须传 as_of，禁止读真实当前时间",
            {"as_of": "评测基准时间，YYYY-MM-DD"}, "read", tool_eval_clock,
        ),
        ToolSpec(
            EVAL_TOOL_NAMES[1], "评测",
            "盲测 K 线：只返回截至 as_of 的日线摘要；必须传 as_of，禁止未来数据",
            {"code": "股票代码", "as_of": "评测基准时间，YYYY-MM-DD", "days": "交易日数，默认 120"},
            "read", tool_eval_kline,
        ),
    ]
