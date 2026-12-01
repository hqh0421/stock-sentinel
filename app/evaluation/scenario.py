"""评测场景定义。

放在 `app/evaluation` 而不是 `app/agent`：评测边界属于判卷系统，
Agent 只消费这里注册出来的白名单工具，不拥有评测规则本身。
"""
from __future__ import annotations

EVAL_TOOL_NAMES = ("get_eval_clock", "get_eval_kline")

FORBIDDEN_TOOL_NAMES = frozenset({
    "get_system_clock", "get_spot", "get_minute", "get_indices", "get_kline",
    "get_sell_target", "get_market_sentiment", "get_sentiment_policy", "get_sentiment_history",
    "list_trades", "get_trade_stats", "get_trade_diagnosis",
    "sync_trade_ledger", "record_trade", "sync_position", "update_account_cash", "waive_time_stop",
})

EVAL_SCENARIO = {
    "id": "eval",
    "name": "盲测评测",
    "desc": "历史/前瞻盲测专用：只给固定 as_of 时钟和截至 as_of 的 K 线，禁止账本、成交、诊断和写工具",
    "trigger": "评测接口调用",
    "max_steps": 6,
    "timeout": 120,
    "tools": list(EVAL_TOOL_NAMES),
}
