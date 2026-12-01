"""龙虎榜 / 人气榜 / 昨日涨停池服务单测。

宿主机通常没装 akshare，所以这里不依赖真实网络与真实包：
统一 patch ``lhb_service._ak`` 返回一个假模块，验证
① 字段规范化 ② 空/异常时优雅降级 ③ 缓存生效。
"""

from __future__ import annotations

import unittest
from unittest import mock

import pandas as pd

from app.services import lhb_service as lhb_mod
from app.services.lhb_service import LhbService


def _fake_ak(lhb_df=None, hot_df=None, prev_df=None):
    """构造一个只含三个方法的假 akshare 模块。"""
    fake = mock.Mock()
    fake.stock_lhb_detail_em.return_value = lhb_df
    fake.stock_hot_rank_em.return_value = hot_df
    fake.stock_zt_pool_previous_em.return_value = prev_df
    return fake


class TestLhb(unittest.TestCase):
    def setUp(self):
        self.svc = LhbService()
        self.df = pd.DataFrame([
            {
                "代码": "000530", "名称": "冰山冷热", "上榜日": "2026-11-27",
                "收盘价": 15.45, "涨跌幅": -4.45,
                "龙虎榜净买额": -3.4e8, "龙虎榜买入额": 3.2e8, "龙虎榜卖出额": 6.7e8,
                "龙虎榜成交额": 9.9e8, "换手率": 22.8,
                "解读": "3家机构卖出", "上榜原因": "日换手率达到20%的前5只证券",
                "上榜后1日": 3.43, "上榜后2日": -1.2, "上榜后5日": None, "上榜后10日": None,
            },
            {
                "代码": "300502", "名称": "新易盛", "上榜日": "2026-11-27",
                "收盘价": 100.0, "涨跌幅": 8.0,
                "龙虎榜净买额": 6.2e8, "龙虎榜买入额": 8e8, "龙虎榜卖出额": 1.8e8,
                "龙虎榜成交额": 9.8e8, "换手率": 10.0,
                "解读": "机构净买入", "上榜原因": "日涨幅偏离值达7%",
                "上榜后1日": 1.0, "上榜后2日": 2.0, "上榜后5日": 3.0, "上榜后10日": 4.0,
            },
        ])

    def test_lhb_ok(self):
        with mock.patch.object(lhb_mod, "_ak", return_value=_fake_ak(lhb_df=self.df)):
            res = self.svc.get_lhb(date="2026-11-27")
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 2)
        self.assertEqual(res["as_of"], "2026-11-27")
        self.assertEqual(res["items"][0]["code"], "000530")
        self.assertEqual(res["items"][0]["next_1d"], 3.43)
        # 净买入排序：新易盛应在前
        self.assertEqual(res["top_buy"][0]["name"], "新易盛")
        self.assertIn("龙虎榜", res["summary"])

    def test_lhb_import_error_degrades(self):
        def boom():
            raise ImportError("no akshare")

        with mock.patch.object(lhb_mod, "_ak", side_effect=boom):
            res = self.svc.get_lhb(date="2026-11-27")
        self.assertFalse(res["ok"])
        self.assertIn("龙虎榜", res["summary"])

    def test_lhb_empty_degrades(self):
        empty = pd.DataFrame()
        with mock.patch.object(lhb_mod, "_ak", return_value=_fake_ak(lhb_df=empty)):
            res = self.svc.get_lhb(date="2026-11-27")
        self.assertFalse(res["ok"])

    def test_lhb_cache_hit(self):
        fake = _fake_ak(lhb_df=self.df)
        with mock.patch.object(lhb_mod, "_ak", return_value=fake):
            self.svc.get_lhb(date="2026-11-27")
            self.svc.get_lhb(date="2026-11-27")
        # 缓存命中后不应再次请求
        self.assertEqual(fake.stock_lhb_detail_em.call_count, 1)


class TestHotRank(unittest.TestCase):
    def setUp(self):
        self.svc = LhbService()
        self.df = pd.DataFrame([
            {"当前排名": 1, "代码": "SZ002242", "股票名称": "九阳股份", "最新价": 41.73, "涨跌幅": -10.01},
            {"当前排名": 2, "代码": "SZ000158", "股票名称": "常山北明", "最新价": 18.48, "涨跌幅": 10.0},
        ])

    def test_hot_ok_and_code_norm(self):
        with mock.patch.object(lhb_mod, "_ak", return_value=_fake_ak(hot_df=self.df)):
            res = self.svc.get_hot_rank()
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 2)
        self.assertEqual(res["items"][0]["code"], "002242")  # SZ 前缀被剥掉
        self.assertIn("Top10", res["summary"])

    def test_hot_cache_ttl(self):
        fake = _fake_ak(hot_df=self.df)
        with mock.patch.object(lhb_mod, "_ak", return_value=fake):
            self.svc.get_hot_rank()
            self.svc.get_hot_rank()
        self.assertEqual(fake.stock_hot_rank_em.call_count, 1)

    def test_hot_empty_degrades(self):
        with mock.patch.object(lhb_mod, "_ak", return_value=_fake_ak(hot_df=pd.DataFrame())):
            res = self.svc.get_hot_rank()
        self.assertFalse(res["ok"])


class TestPrevLimitUp(unittest.TestCase):
    def setUp(self):
        self.svc = LhbService()
        self.df = pd.DataFrame([
            {"代码": "920298", "名称": "腾信精密", "涨跌幅": 10.01, "最新价": 97.66,
             "涨停价": 121.0, "成交额": 4.8e8, "换手率": 31.2,
             "昨日封板时间": "134407", "昨日连板数": 2, "涨停统计": "2/1", "所属行业": "专用设备"},
            {"代码": "002197", "名称": "证通电子", "涨跌幅": 3.2, "最新价": 8.54,
             "涨停价": 8.54, "成交额": 3.1e7, "换手率": 0.68,
             "昨日封板时间": "09:31", "昨日连板数": 1, "涨停统计": "1/1", "所属行业": "计算机"},
        ])

    def test_prev_ok_promote_rate(self):
        with mock.patch.object(lhb_mod, "_ak", return_value=_fake_ak(prev_df=self.df)):
            res = self.svc.get_prev_limit_up(date="2026-12-01")
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 2)
        # 只有一只涨幅≥9.8%，晋级率应约 0.5
        self.assertEqual(res["promoted_count"], 1)
        self.assertAlmostEqual(res["promote_rate"], 0.5, places=4)
        self.assertEqual(res["items"][0]["boards"], 2)
        self.assertIn("晋级率", res["summary"])

    def test_prev_empty_degrades(self):
        with mock.patch.object(lhb_mod, "_ak", return_value=_fake_ak(prev_df=pd.DataFrame())):
            res = self.svc.get_prev_limit_up(date="2026-12-01")
        self.assertFalse(res["ok"])


class TestStockCapital(unittest.TestCase):
    """个股资金三件套。资金流走 stock_service（宿主机缺 akshare 时不可导入），
    因此这里 patch 掉 _stock_money_flow，只验证聚合与降级逻辑。"""

    def setUp(self):
        self.svc = LhbService()
        self.lhb_dates = pd.DataFrame({"序号": [1, 2], "股票代码": ["000530", "000530"],
                                       "交易日": ["2026-11-27", "2026-11-26"]})
        self.buy_seats = pd.DataFrame([
            {"交易营业部名称": "国信证券浙江互联网分公司", "买入金额": 1.1e8,
             "卖出金额": 5.7e7, "净额": 5.7e7, "类型": "日换手率达到20%的前5只证券"},
        ])
        self.sell_seats = pd.DataFrame([
            {"交易营业部名称": "机构专用", "买入金额": 1.1e6,
             "卖出金额": 1.6e8, "净额": -1.6e8, "类型": "日换手率达到20%的前5只证券"},
        ])
        self.hot_df = pd.DataFrame([
            {"时间": "2026-11-01", "排名": 1838, "新晋粉丝": 0.26, "铁杆粉丝": 0.73},
            {"时间": "2026-11-27", "排名": 571, "新晋粉丝": 0.37, "铁杆粉丝": 0.63},
        ])

    def _fake_ak_stock(self):
        fake = mock.Mock()
        fake.stock_lhb_stock_detail_date_em.return_value = self.lhb_dates
        fake.stock_lhb_stock_detail_em.side_effect = [self.buy_seats, self.sell_seats]
        fake.stock_hot_rank_detail_em.return_value = self.hot_df
        return fake

    def test_capital_ok(self):
        money = {"ok": True, "recent": [{"date": "2026-11-27", "main_net_in": 1.2e7}], "net_sum": 1.2e7}
        with mock.patch.object(lhb_mod, "_ak", return_value=self._fake_ak_stock()), \
             mock.patch.object(LhbService, "_stock_money_flow", return_value=money):
            res = self.svc.get_stock_capital("000530")
        self.assertTrue(res["ok"])
        self.assertEqual(res["code"], "000530")
        self.assertEqual(res["lhb"]["count"], 2)
        self.assertEqual(res["lhb"]["details"][0]["buy_seats"][0]["name"], "国信证券浙江互联网分公司")
        self.assertEqual(res["hot"]["latest_rank"], 571)
        # 排名从 1838 升到 571，delta 应为正
        self.assertEqual(res["hot"]["rank_delta"], 1838 - 571)
        self.assertIn("资金动向", res["summary"])

    def test_capital_partial_failure_still_ok(self):
        """龙虎榜失败但资金流/人气成功时，整体仍应 ok。"""
        money = {"ok": True, "recent": [], "net_sum": None}
        with mock.patch.object(lhb_mod, "_ak", side_effect=RuntimeError("ak down")), \
             mock.patch.object(LhbService, "_stock_money_flow", return_value=money):
            res = self.svc.get_stock_capital("000530")
        # 龙虎榜与人气都失败 → 只有资金流成功
        self.assertTrue(res["ok"])
        self.assertFalse(res["lhb"]["ok"])
        self.assertFalse(res["hot"]["ok"])

    def test_capital_bad_code(self):
        with mock.patch.object(lhb_mod, "_ak", side_effect=RuntimeError("should not call")):
            res = self.svc.get_stock_capital("not-a-code")
        self.assertFalse(res["ok"])
        self.assertIn("无法识别", res["summary"])

    def test_capital_cache(self):
        money = {"ok": True, "recent": [], "net_sum": None}
        fake = self._fake_ak_stock()
        with mock.patch.object(lhb_mod, "_ak", return_value=fake), \
             mock.patch.object(LhbService, "_stock_money_flow", return_value=money):
            self.svc.get_stock_capital("000530")
            self.svc.get_stock_capital("000530")
        # 缓存命中，日期接口只应被调用一次
        self.assertEqual(fake.stock_lhb_stock_detail_date_em.call_count, 1)


class TestHelpers(unittest.TestCase):
    def test_neg_streak_counts_from_latest(self):
        rows = [
            {"main_net_in": -1e7}, {"main_net_in": -2e7}, {"main_net_in": -3e7},
            {"main_net_in": 5e6}, {"main_net_in": -9e7},
        ]
        self.assertEqual(lhb_mod._neg_streak(rows), 3)

    def test_neg_streak_stops_at_positive(self):
        rows = [{"main_net_in": 1e6}, {"main_net_in": -1e7}]
        self.assertEqual(lhb_mod._neg_streak(rows), 0)

    def test_neg_streak_handles_missing(self):
        self.assertEqual(lhb_mod._neg_streak([{"main_net_in": None}]), 0)
        self.assertEqual(lhb_mod._neg_streak([]), 0)

    def test_norm_code_variants(self):
        for raw in ("SZ002242", "002242.SZ", "002242", "sz002242"):
            self.assertEqual(lhb_mod._norm_code(raw), "002242")

    def test_float_nan_is_none(self):
        self.assertIsNone(lhb_mod._f(float("nan")))
        self.assertIsNone(lhb_mod._f(""))
        self.assertEqual(lhb_mod._f("1.5"), 1.5)


if __name__ == "__main__":
    unittest.main()
