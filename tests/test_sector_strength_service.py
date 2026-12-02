"""板块强度服务：榜单摘要与失败降级。"""
from __future__ import annotations

import unittest
from unittest import mock

import pandas as pd

from tests import assert_isolated

from app.services import sector_strength_service as module


class _AkWithData:
    def stock_board_industry_name_em(self):
        return pd.DataFrame([
            {"板块名称": "半导体", "涨跌幅": "3.2"},
            {"板块名称": "银行", "涨跌幅": "-0.5"},
        ])

    def stock_board_concept_name_em(self):
        return pd.DataFrame([
            {"板块名称": "AI算力", "涨跌幅": "4.1"},
            {"板块名称": "低空经济", "涨跌幅": "1.8"},
        ])

    def stock_sector_fund_flow_rank(self, indicator: str, sector_type: str):
        return pd.DataFrame([
            {"名称": "半导体", "今日主力净流入-净额": "1200000000"},
            {"名称": "银行", "今日主力净流入-净额": "-300000000"},
        ])


class _AkEmpty:
    def stock_board_industry_name_em(self):
        return pd.DataFrame()

    def stock_board_concept_name_em(self):
        return pd.DataFrame()

    def stock_sector_fund_flow_rank(self, indicator: str, sector_type: str):
        return pd.DataFrame()


class TestSectorStrengthService(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        assert_isolated()

    def setUp(self) -> None:
        module.sector_strength_service._cache = None
        module.sector_strength_service._cached_at = 0.0

    def test_summary_contains_industry_concept_and_flow(self) -> None:
        with mock.patch.object(module, "_ak", return_value=_AkWithData()):
            result = module.sector_strength_service.get_sector_strength()
        self.assertTrue(result["ok"], msg=str(result))
        self.assertEqual(result["industry_top"][0]["name"], "半导体")
        self.assertEqual(result["concept_top"][0]["name"], "AI算力")
        self.assertEqual(result["flow_top"][0]["net"], 12.0)
        self.assertIn("不构成买卖建议", result["summary"])

    def test_empty_data_degrades_without_buy_advice(self) -> None:
        with mock.patch.object(module, "_ak", return_value=_AkEmpty()):
            result = module.sector_strength_service.get_sector_strength()
        self.assertFalse(result["ok"])
        self.assertIn("不可用", result["summary"])

    def test_cache_second_call_does_not_hit_akshare(self) -> None:
        ak = mock.Mock(wraps=_AkWithData())
        with mock.patch.object(module, "_ak", return_value=ak):
            module.sector_strength_service.get_sector_strength()
            module.sector_strength_service.get_sector_strength()
        self.assertEqual(ak.stock_board_industry_name_em.call_count, 1)


if __name__ == "__main__":
    unittest.main()
