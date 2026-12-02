"""提示词调用时机覆盖：十类旧缺口 + 六个新增工具。"""
from __future__ import annotations

import unittest

from tests import assert_isolated

from app.agent import SCENARIOS, prompts


class TestPromptToolUsage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        assert_isolated()

    def test_prompt_names_every_tool_with_call_timing(self) -> None:
        prompt = prompts.build_system_prompt("copilot", "tool-a")
        names = [
            "get_spot", "get_lhb", "get_hot_rank", "get_prev_limit_up",
            "evaluate_factor", "get_alert_rules", "list_strategies", "list_trades",
            "run_factor_backtest", "run_monitor",
            "set_alert_rule", "add_favorite", "remove_favorite",
            "get_portfolio_performance", "get_event_risk", "get_sector_strength",
        ]
        missing = [name for name in names if name not in prompt]
        self.assertEqual(missing, [], msg=f"提示词缺少调用时机：{missing}")

    def test_every_named_tool_is_reachable_from_some_scenario(self) -> None:
        names = [
            "get_spot", "get_lhb", "get_hot_rank", "get_prev_limit_up",
            "evaluate_factor", "get_alert_rules", "list_strategies", "list_trades",
            "run_factor_backtest", "run_monitor",
            "set_alert_rule", "add_favorite", "remove_favorite",
            "get_portfolio_performance", "get_event_risk", "get_sector_strength",
        ]
        reachable = {tool for cfg in SCENARIOS.values() for tool in cfg["tools"]}
        missing = [name for name in names if name not in reachable]
        self.assertEqual(missing, [], msg=f"工具注册但场景不可达：{missing}")


if __name__ == "__main__":
    unittest.main()
