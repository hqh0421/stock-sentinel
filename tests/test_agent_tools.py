"""新增 Agent 工具 P0/P1 回归：写规则、自选增删、组合绩效。"""
from __future__ import annotations

import unittest
from unittest import mock

from tests import assert_isolated

from app.agent import tools
from app.services.alert_service import AlertService


class _AlertHost:
    def __init__(self) -> None:
        self.data: dict = {}

    def load_alert_rules_raw(self, defaults):
        return self.data or defaults

    def save_alert_rules_raw(self, data):
        self.data = data


class TestAlertStockRules(unittest.TestCase):
    def test_stock_rules_round_trip_and_invalid_drop(self) -> None:
        host = _AlertHost()
        svc = AlertService(host)
        saved = svc.save_alert_rules({"stock_rules": [
            {"code": "600519.SH", "condition": "price_below", "threshold": 1400, "note": "跌破提醒"},
            {"code": "000001.SZ", "condition": "bad_condition", "threshold": 10},
            {"code": "000002.SZ", "condition": "price_above", "threshold": -1},
        ]})
        self.assertEqual(len(saved["stock_rules"]), 1)
        reread = svc.get_alert_rules()
        self.assertEqual(reread["stock_rules"][0]["condition"], "price_below")
        self.assertEqual(reread["stock_rules"][0]["threshold"], 1400.0)


class TestAgentToolRegistration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        assert_isolated()

    def test_write_tools_are_in_auto_whitelist(self) -> None:
        for name in ("set_alert_rule", "add_favorite", "remove_favorite"):
            self.assertIn(name, tools._AUTO_WRITE_TOOLS)

    def test_new_tools_are_registered(self) -> None:
        for name in ("set_alert_rule", "add_favorite", "remove_favorite",
                     "get_portfolio_performance", "get_event_risk", "get_sector_strength"):
            self.assertIn(name, tools.TOOL_MAP)

    def test_set_alert_rule_writes_and_rereads(self) -> None:
        rules = {"dingtalk": {}, "stock_rules": []}

        def _save(payload):
            rules.clear()
            rules.update(payload)
            return dict(payload)

        with mock.patch.object(tools.stock_service, "_normalize_stock_code",
                               return_value={"digits": "600519", "market": "sh"}), \
             mock.patch.object(tools.stock_service, "get_alert_rules", side_effect=lambda: dict(rules)), \
             mock.patch.object(tools.stock_service, "save_alert_rules", side_effect=_save):
            result = tools.tool_set_alert_rule({
                "code": "600519", "condition": "price_below", "threshold": 1400, "note": "跌破提醒",
            })
        self.assertTrue(result["ok"], msg=str(result))
        self.assertIn("600519.SH", result["text"])
        self.assertEqual(result["data"]["rule"]["threshold"], 1400.0)

    def test_set_alert_rule_rejects_missing_threshold(self) -> None:
        result = tools.tool_set_alert_rule({"code": "600519", "condition": "price_below"})
        self.assertFalse(result["ok"])

    def test_add_favorite_is_idempotent(self) -> None:
        saved: set = set()
        with mock.patch.object(tools.stock_service, "_normalize_stock_code",
                               return_value={"digits": "002230", "market": "sz"}), \
             mock.patch.object(tools.stock_service, "is_favorite", side_effect=lambda s: s in saved), \
             mock.patch.object(tools.stock_service, "add_favorite", side_effect=lambda s, **kw: saved.add(s)), \
             mock.patch.object(tools.stock_service, "get_favorites_list",
                               return_value=[{"secID": "002230.SZ", "shares": 0, "cost": 0}]):
            first = tools.tool_add_favorite({"code": "002230"})
            second = tools.tool_add_favorite({"code": "002230"})
        self.assertTrue(first["ok"])
        self.assertTrue(second["ok"])
        self.assertTrue(first["data"]["added"])
        self.assertFalse(second["data"]["added"])
        self.assertIn("未重复新增", second["text"])

    def test_remove_favorite_rejects_missing(self) -> None:
        with mock.patch.object(tools.stock_service, "_normalize_stock_code",
                               return_value={"digits": "600519", "market": "sh"}), \
             mock.patch.object(tools.stock_service, "is_favorite", return_value=False):
            result = tools.tool_remove_favorite({"code": "600519"})
        self.assertFalse(result["ok"])
        self.assertIn("不在自选", result["text"])

    def test_portfolio_performance_reports_four_metrics(self) -> None:
        payload = {
            "ok": True,
            "range": {"start": "2026-01-01", "end": "2026-12-01", "days": 180},
            "summary": {"total_return_pct": 3.2, "xirr_pct": 2.5,
                        "max_drawdown_pct": -8.1, "excess_pct": 1.4},
            "benchmark": {"available": True, "name": "沪深300"},
            "warnings": [],
        }
        with mock.patch.object(tools.performance_service, "analyze", return_value=payload):
            result = tools.tool_portfolio_performance({"days": 180})
        self.assertTrue(result["ok"])
        for token in ("区间收益", "XIRR", "最大回撤", "基准差"):
            self.assertIn(token, result["text"])

    def test_portfolio_performance_marks_benchmark_unavailable(self) -> None:
        payload = {
            "ok": True,
            "range": {"start": "2026-01-01", "end": "2026-12-01", "days": 180},
            "summary": {"total_return_pct": 3.2, "xirr_pct": None,
                        "max_drawdown_pct": -8.1, "excess_pct": None},
            "benchmark": {"available": False, "name": "沪深300"},
            "warnings": [],
        }
        with mock.patch.object(tools.performance_service, "analyze", return_value=payload):
            result = tools.tool_portfolio_performance({})
        self.assertIn("基准差：不可用", result["text"])
    def test_event_risk_tool_resolves_stock_name(self) -> None:
        with mock.patch.object(tools.stock_service, "_normalize_stock_code",
                               return_value={"digits": "600519", "market": "sh"}), \
             mock.patch.object(tools.event_risk_service, "get_event_risk",
                               return_value={"ok": True, "summary": "600519 事件风险摘要"}) as fetch:
            result = tools.tool_event_risk({"code": "贵州茅台"})
        self.assertTrue(result["ok"])
        fetch.assert_called_once_with(code="600519.SH")


if __name__ == "__main__":
    unittest.main()
