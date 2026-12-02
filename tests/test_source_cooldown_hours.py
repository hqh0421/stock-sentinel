"""行情源冷却：非交易时段的空报价不能误伤源。"""
from __future__ import annotations

import unittest
from unittest import mock

from tests import assert_isolated

from app.services.stock_service import StockService


class _ZeroPriceTool:
    is_ready_calls = 0

    def is_ready(self) -> bool:
        self.is_ready_calls += 1
        return True

    def fetch_spot_quotes(self, codes, timeout_sec: float = 8.0):
        return {"002558": {"price": 0.0}}


class TestSourceCooldownHours(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        assert_isolated()

    def setUp(self) -> None:
        self.svc = StockService.__new__(StockService)
        self.svc._source_health = {}

    def test_no_quote_failure_outside_trading_is_ignored(self) -> None:
        with mock.patch("app.services.stock_service.is_trading_now", return_value=False):
            for _ in range(3):
                self.svc._note_no_quote_failure("amazingdata", "pool ready but no valid quote", threshold=1)
        self.assertFalse(self.svc.source_health_snapshot())

    def test_no_quote_failure_during_trading_still_cooldowns(self) -> None:
        with mock.patch("app.services.stock_service.is_trading_now", return_value=True):
            self.svc._note_no_quote_failure("amazingdata", "pool ready but no valid quote", threshold=1)
        health = self.svc.source_health_snapshot()
        self.assertIn("amazingdata", health)
        self.assertGreater(health["amazingdata"]["remaining_sec"], 0)

    def test_fetch_amazingdata_quote_does_not_cooldown_before_open(self) -> None:
        tool = _ZeroPriceTool()
        with mock.patch.object(self.svc, "_get_amazingdata_tool", return_value=tool), \
             mock.patch("app.services.stock_service.is_trading_now", return_value=False):
            for _ in range(3):
                self.assertEqual(self.svc._fetch_amazingdata_quote("002558"), {})
        self.assertFalse(self.svc.source_health_snapshot())

    def test_fetch_amazingdata_quote_cooldowns_during_session(self) -> None:
        tool = _ZeroPriceTool()
        with mock.patch.object(self.svc, "_get_amazingdata_tool", return_value=tool), \
             mock.patch("app.services.stock_service.is_trading_now", return_value=True):
            self.assertEqual(self.svc._fetch_amazingdata_quote("002558"), {})
            self.assertEqual(self.svc._fetch_amazingdata_quote("002558"), {})
        health = self.svc.source_health_snapshot()
        self.assertIn("amazingdata", health)


if __name__ == "__main__":
    unittest.main()
