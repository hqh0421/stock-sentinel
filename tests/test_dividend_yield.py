"""股息率口径测试：派息单位、实施状态、12 个月窗口、买入时比值。"""
import datetime
import json
import time
import unittest
from unittest import mock

from app.services import dividend_yield_service as dsvc


def _row(date, cash, progress="实施"):
    return {"除权除息日": date, "派息": cash, "进度": progress}


class TestDividendYield(unittest.TestCase):
    def setUp(self):
        dsvc._CACHE.clear()
        # 真实 SQLite 里可能有上次跑出来的缓存，会盖掉测试桩，先清掉
        try:
            from app.db.database import set_meta

            for code in ("601318", "002230"):
                set_meta(dsvc._cache_key(code), "")
        except Exception:
            pass

    def test_ttm_uses_per_share_and_implemented_only(self):
        today = datetime.date.today()
        rows = [
            _row((today - datetime.timedelta(days=30)).isoformat(), 10.0),
            _row((today - datetime.timedelta(days=300)).isoformat(), 5.0),
            _row((today - datetime.timedelta(days=400)).isoformat(), 99.0),
            _row((today - datetime.timedelta(days=10)).isoformat(), 88.0, "预案"),
        ]
        self.assertAlmostEqual(dsvc._ttm_dps(rows, today), 1.5)  # (10+5)/10

    def test_ratio_current_over_entry(self):
        today = datetime.date.today()
        entry = (today - datetime.timedelta(days=400)).isoformat()
        rows = [
            # 建仓时点往前 12 个月：只有这一笔
            _row((today - datetime.timedelta(days=430)).isoformat(), 10.0),
            # 当前往前 12 个月：这一笔
            _row((today - datetime.timedelta(days=30)).isoformat(), 20.0),
        ]
        with mock.patch.object(dsvc, "_fetch_rows", return_value=rows):
            out = dsvc.get_dividend_yield("601318.SH", price=20.0, cost=10.0, entry_date=entry)
        self.assertTrue(out["ok"])
        self.assertAlmostEqual(out["current_yield_pct"], 10.0)  # 2元 / 20元
        self.assertAlmostEqual(out["buy_yield_pct"], 10.0)      # 1元 / 10元
        self.assertAlmostEqual(out["ratio"], 1.0)

    def test_missing_entry_goes_pending_not_zero(self):
        rows = [_row(datetime.date.today().isoformat(), 10.0)]
        with mock.patch.object(dsvc, "_fetch_rows", return_value=rows):
            out = dsvc.get_dividend_yield("601318.SH", price=10.0, cost=10.0, entry_date=None)
        self.assertIsNone(out["ratio"])
        self.assertTrue(any("建仓日期" in p for p in out["pending"]))

    def test_no_dividend_at_entry_is_not_comparable(self):
        today = datetime.date.today()
        rows = [_row(today.isoformat(), 10.0)]
        with mock.patch.object(dsvc, "_fetch_rows", return_value=rows):
            out = dsvc.get_dividend_yield(
                "002230.SZ", price=10.0, cost=10.0,
                entry_date=(today - datetime.timedelta(days=800)).isoformat(),
            )
        self.assertIsNone(out["buy_yield_pct"])
        self.assertIsNone(out["ratio"])
        self.assertTrue(any("不可比" in p for p in out["pending"]))

    def test_success_writes_disk_cache(self):
        # 真实 akshare 返回 date/NaT 对象，不是纯字符串；缓存序列化必须容得下
        rows = [{"除权除息日": datetime.date.today(), "派息": 10.0, "进度": "实施"}]
        with mock.patch.object(dsvc, "_fetch_rows", return_value=rows), \
                mock.patch("app.db.database.get_meta", return_value=None), \
                mock.patch("app.db.database.set_meta") as save:
            dsvc.get_dividend_yield("601318.SH", price=10.0, cost=10.0)
        self.assertTrue(save.called)
        payload = json.loads(save.call_args.args[1])  # 能 loads 就说明 date 已转成字符串
        self.assertEqual(len(payload["rows"]), 1)
        self.assertEqual(payload["rows"][0]["进度"], "实施")

    def test_disk_cache_survives_restart(self):
        """容器重启后内存空了，也应从 SQLite 恢复，不再拉外部接口。"""
        rows = [_row(datetime.date.today().isoformat(), 10.0)]
        cached = json.dumps({"ts": time.time(), "rows": rows, "err": None})
        with mock.patch.object(dsvc, "_fetch_rows", side_effect=AssertionError("不应联网")) as fetch, \
                mock.patch("app.db.database.get_meta", return_value=cached):
            out = dsvc.get_dividend_yield("601318.SH", price=10.0, cost=10.0)
        self.assertIsNotNone(out["current_yield_pct"])
        fetch.assert_not_called()

    def test_fetch_error_is_pending_and_not_cached(self):
        with mock.patch.object(dsvc, "_fetch_rows", side_effect=RuntimeError("boom")):
            first = dsvc.get_dividend_yield("601318.SH", price=10.0, cost=10.0)
        self.assertFalse(first["ok"])
        self.assertEqual(dsvc._CACHE, {})  # 失败不写缓存


if __name__ == "__main__":
    unittest.main()
