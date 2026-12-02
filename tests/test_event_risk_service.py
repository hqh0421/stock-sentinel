"""事件风险服务：解禁 + 业绩预告摘要与降级。"""
from __future__ import annotations

import datetime
import unittest
from unittest import mock

import pandas as pd

from tests import assert_isolated

from app.services import event_risk_service as module


class _AkWithData:
    def __init__(self, release_date: str) -> None:
        self.release_date = release_date

    def stock_restricted_release_queue_em(self, symbol: str):
        return pd.DataFrame([{
            "股票代码": "600519",
            "解禁时间": self.release_date,
            "限售股类型": "定向增发",
            "占总股本比例": "3.5",
        }])

    def stock_yjyg_em(self, date: str):
        return pd.DataFrame([{
            "股票代码": "600519",
            "业绩预告类型": "预增",
            "变动幅度": "25.0",
            "公告日期": date,
        }])


class _AkEmpty:
    def stock_restricted_release_queue_em(self, symbol: str):
        return pd.DataFrame()

    def stock_yjyg_em(self, date: str):
        return pd.DataFrame()


class TestEventRiskService(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        assert_isolated()

    def setUp(self) -> None:
        module.event_risk_service._cache.clear()

    def test_summary_contains_release_and_forecast(self) -> None:
        release_date = (datetime.date.today() + datetime.timedelta(days=10)).isoformat()
        with mock.patch.object(module, "_ak", return_value=_AkWithData(release_date)):
            result = module.event_risk_service.get_event_risk("600519")
        self.assertTrue(result["ok"], msg=str(result))
        self.assertEqual(result["code"], "600519")
        self.assertEqual(len(result["release"]), 1)
        self.assertEqual(result["release"][0]["ratio_pct"], 3.5)
        self.assertIn("未来 30 天查到 1 条解禁记录", result["summary"])
        self.assertIn("预增", result["summary"])

    def test_empty_data_is_not_reported_as_no_risk(self) -> None:
        with mock.patch.object(module, "_ak", return_value=_AkEmpty()):
            result = module.event_risk_service.get_event_risk("600519")
        self.assertTrue(result["ok"])
        self.assertIn("未查到未来 30 天解禁记录（不等于无风险）", result["summary"])

    def test_akshare_missing_returns_ok_false(self) -> None:
        with mock.patch.object(module, "_ak", side_effect=ImportError("no ak")):
            result = module.event_risk_service.get_event_risk("600519")
        self.assertFalse(result["ok"])
        self.assertIn("akshare", result["reason"])


if __name__ == "__main__":
    unittest.main()
