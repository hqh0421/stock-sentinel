"""回归测试：前端「刷新行情」的 refresh 必须一路传到取价层。

背景（2026-12-01 盘中事故）：get_favorites_list 接收 force_refresh 却在调用
get_stock_spot_info 时漏传，导致「刷新行情」按钮点了也只吃 20s 缓存，
页面最新价与实时行情对不上。此测试钉住这条链路，断链即红。
"""
import importlib.util
import unittest
from unittest import mock

from app.core import context as user_context

_HAS_PANDAS = importlib.util.find_spec("pandas") is not None

_FAV = {"secID": "002230.SZ", "shares": 0, "cost": 0.0, "pool": ""}


@unittest.skipUnless(_HAS_PANDAS, "stock_service 依赖 pandas（宿主机未装，容器内运行）")
class TestQuoteRefreshPropagation(unittest.TestCase):
    def setUp(self):
        # _favorite_cache 是按 user_id 分桶的属性，读写都要解析 uid；
        # 测试库里没有用户，直接固定 uid=1 并预置该桶，绕开数据库。
        self._token = user_context.set_current_user_id(1)

    def tearDown(self):
        user_context.reset_current_user_id(self._token)

    def test_force_refresh_reaches_spot_layer(self):
        from app.services.stock_service import stock_service

        captured = []
        with mock.patch.object(stock_service, "_fav_caches", {1: [dict(_FAV)]}), \
                mock.patch.object(stock_service, "get_stock_spot_info",
                                  side_effect=lambda sec_id, **kw: captured.append(kw) or {}):
            stock_service.get_favorites_list(force_refresh=True, include_quotes=True)
        self.assertTrue(captured, "未调用取价层")
        self.assertIs(captured[0].get("force_refresh"), True,
                      "force_refresh 未透传到 get_stock_spot_info——刷新按钮会失效")

    def test_default_refresh_uses_cache(self):
        from app.services.stock_service import stock_service

        captured = []
        with mock.patch.object(stock_service, "_fav_caches", {1: [dict(_FAV)]}), \
                mock.patch.object(stock_service, "get_stock_spot_info",
                                  side_effect=lambda sec_id, **kw: captured.append(kw) or {}):
            stock_service.get_favorites_list(include_quotes=True)
        self.assertTrue(captured)
        self.assertIs(captured[0].get("force_refresh"), False)


if __name__ == "__main__":
    unittest.main()
