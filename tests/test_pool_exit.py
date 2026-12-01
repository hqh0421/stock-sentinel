"""四池止盈阶梯 + 时间止损 → 可执行的减仓指令。

以前 take_profit_plan / time_stop_state 只有测试在调，规则停在配置里；
现在通过 _pool_exit_plan 接进卖出计划，这里锁死优先级与边界。
"""
import unittest

from app.services.sell_target_service import _format_pool_exit, _pool_exit_plan


class TestPoolExitTakeProfit(unittest.TestCase):
    def test_catalyst_hits_first_tier(self):
        """催化 +20% 达到 T1(+18%)，卖 50%，1000 股 → 500 股。"""
        plan = _pool_exit_plan("catalyst", 20.0, 1000, 10.0, True)
        self.assertTrue(plan["applied"])
        self.assertEqual(len(plan["orders"]), 1)
        order = plan["orders"][0]
        self.assertEqual(order["action"], "reduce")
        self.assertAlmostEqual(order["sell_pct"], 50.0)
        self.assertEqual(order["shares"], 500)
        self.assertAlmostEqual(order["amount"], 5000.0)

    def test_catalyst_hits_second_tier_sells_all(self):
        plan = _pool_exit_plan("catalyst", 35.0, 1000, 10.0, True)
        self.assertEqual(len(plan["orders"]), 1)
        self.assertAlmostEqual(plan["orders"][0]["sell_pct"], 100.0)
        self.assertEqual(plan["orders"][0]["shares"], 1000)

    def test_below_tier_gives_distance_hint(self):
        plan = _pool_exit_plan("catalyst", 5.0, 1000, 10.0, True)
        self.assertEqual(plan["orders"], [])
        self.assertTrue(any("还差" in w for w in plan["warnings"]), plan["warnings"])

    def test_round_lot_never_oversells(self):
        """150 股按 50% 减，应取整到 0 手（宁可少卖，不报错单）。"""
        plan = _pool_exit_plan("catalyst", 20.0, 150, 10.0, True)
        self.assertEqual(plan["orders"], [])

    def test_recover_principal_uses_ratio(self):
        """长赛道 +50% 档是「卖 2/3 收回本金」，比例由公式算，不是写死。"""
        plan = _pool_exit_plan("long_track", 60.0, 1000, 10.0, True)
        self.assertEqual(len(plan["orders"]), 1)
        self.assertGreater(plan["orders"][0]["sell_pct"], 0)
        self.assertLessEqual(plan["orders"][0]["sell_pct"], 100)


class TestPoolExitTimeStop(unittest.TestCase):
    def test_hard_stop_weeks_clears(self):
        """催化满 8 周无条件清仓，优先级高于止盈。"""
        plan = _pool_exit_plan("catalyst", 20.0, 1000, 10.0, True, weeks_held=8.5)
        self.assertEqual(len(plan["orders"]), 1)
        self.assertEqual(plan["orders"][0]["action"], "clear")
        self.assertEqual(plan["orders"][0]["shares"], 1000)

    def test_review_weeks_halves_when_not_started(self):
        plan = _pool_exit_plan("catalyst", 0.0, 1000, 10.0, True, weeks_held=4.5)
        self.assertEqual(len(plan["orders"]), 1)
        self.assertEqual(plan["orders"][0]["action"], "reduce")
        self.assertAlmostEqual(plan["orders"][0]["sell_pct"], 50.0)

    def test_review_weeks_holds_when_started(self):
        """满观察周数但催化已启动 → 不减，避免砍掉正在走的行情。"""
        plan = _pool_exit_plan("catalyst", 8.0, 1000, 10.0, True,
                               weeks_held=4.5, has_started=True)
        self.assertEqual(plan["orders"], [])

    def test_no_buy_date_skips_time_stop(self):
        """没记买入日期就不判时间止损，不能按 0 周瞎判。"""
        plan = _pool_exit_plan("catalyst", 20.0, 1000, 10.0, True, weeks_held=None)
        self.assertIsNone(plan["time_stop"])
        # 仍然按止盈档给指令
        self.assertEqual(len(plan["orders"]), 1)

    def test_pool_without_time_rules_ignores_weeks(self):
        plan = _pool_exit_plan("dividend", 1.0, 1000, 10.0, True, weeks_held=50.0)
        self.assertFalse(plan["time_stop"]["applies"])
        self.assertEqual(plan["orders"], [])


class TestPoolExitGuards(unittest.TestCase):
    def test_unclassified_stock_skips(self):
        plan = _pool_exit_plan(None, 30.0, 1000, 10.0, True)
        self.assertFalse(plan["applied"])
        self.assertEqual(plan["orders"], [])
        self.assertTrue(plan["reason"])

    def test_no_holding_warns_but_keeps_ratio(self):
        plan = _pool_exit_plan("catalyst", 20.0, 0, 10.0, False)
        self.assertTrue(any("未记录持股数" in w for w in plan["warnings"]), plan["warnings"])

    def test_format_text_is_actionable(self):
        plan = _pool_exit_plan("catalyst", 20.0, 1000, 10.0, True)
        text = _format_pool_exit(plan)
        self.assertIn("减仓", text)
        self.assertIn("500 股", text)

    def test_format_without_orders(self):
        plan = _pool_exit_plan("catalyst", 1.0, 1000, 10.0, True)
        self.assertIn("暂不触发", _format_pool_exit(plan))


class TestPreviouslySkippedTiers(unittest.TestCase):
    """配置里写了、但 take_profit_plan 以前静默跳过的两类触发条件。"""

    def test_reach_v3_pending_without_context(self):
        plan = _pool_exit_plan("value", 50.0, 1000, 10.0, True)
        self.assertTrue(any("V3 档" in w for w in plan["warnings"]), plan["warnings"])
        self.assertEqual(plan["take_profit"]["trigger_pct"], 50.0)
        self.assertTrue(plan["take_profit"]["recover_principal"])

    def test_reach_v3_triggers_at_ceiling(self):
        # 只给 V3 档：gain 未到 50% 的第一档，但价格摸到估值上限 → 尾仓收尾
        plan = _pool_exit_plan("value", 10.0, 1000, 10.0, True,
                               tp_context={"price": 10.0, "v3_price": 10.0})
        self.assertEqual(len(plan["orders"]), 1)
        self.assertEqual(plan["take_profit"]["trigger"], "reach_v3")

    def test_dividend_yield_tier_pending(self):
        plan = _pool_exit_plan("dividend", 5.0, 1000, 10.0, True)
        self.assertTrue(any("股息率档" in w for w in plan["warnings"]), plan["warnings"])

    def test_dividend_yield_tier_triggers_with_ratio(self):
        plan = _pool_exit_plan("dividend", 5.0, 1000, 10.0, True,
                               tp_context={"dividend_yield_ratio": 0.55})
        self.assertEqual(len(plan["orders"]), 1)
        self.assertEqual(plan["take_profit"]["trigger"], "dividend_yield_below_buy_ratio")


class TestTimeStopOverrideInSellPlan(unittest.TestCase):
    def test_override_waives_clear_but_keeps_trace(self):
        override = {"expires_on": "2026-12-31", "reason": "等反弹兑现", "basis": "题材未炒作"}
        plan = _pool_exit_plan("catalyst", 20.0, 1000, 10.0, True,
                               weeks_held=9.0, override=override)
        self.assertEqual(plan["orders"], [])
        self.assertEqual(len(plan["waived"]), 1)
        self.assertTrue(any("豁免" in w for w in plan["warnings"]), plan["warnings"])
        self.assertIn("豁免", _format_pool_exit(plan))


class TestAgentAdjustmentBounds(unittest.TestCase):
    def test_rejects_out_of_range_and_missing_basis(self):
        from app.services.sell_target_service import _normalize_adjustments
        warnings = []
        out = _normalize_adjustments(
            {"valuation_bias": 0.5, "reason": "我觉得能涨", "basis": "直觉"}, warnings)
        self.assertFalse(out["applied"])
        self.assertTrue(out["rejected"])
        self.assertTrue(warnings)

    def test_accepts_bounded_adjustment_with_evidence(self):
        from app.services.sell_target_service import _normalize_adjustments
        out = _normalize_adjustments({
            "valuation_bias": 0.08, "stop_tighten": 0.2,
            "reason": "三季报净利同比转正", "basis": "公司2026Q3财报披露净利由亏转盈",
        }, [])
        self.assertTrue(out["applied"])
        self.assertAlmostEqual(out["valuation_bias"], 0.08)
        self.assertAlmostEqual(out["stop_tighten"], 0.2)


if __name__ == "__main__":
    unittest.main()
