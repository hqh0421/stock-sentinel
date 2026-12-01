"""Agent 评测子系统：冻结案例、判卷结算、报告与盲测工具。

与 `app.agent` 的边界：Agent 负责生成答案；本包负责生成隔离、答案冻结和结果揭盲。
"""
from __future__ import annotations

from .scenario import EVAL_SCENARIO, EVAL_TOOL_NAMES, FORBIDDEN_TOOL_NAMES
from .service import report, settle_case, freeze_case

__all__ = [
    "EVAL_SCENARIO",
    "EVAL_TOOL_NAMES",
    "FORBIDDEN_TOOL_NAMES",
    "freeze_case",
    "settle_case",
    "report",
]
