"""财报工具数据层测试：报表选择、列裁剪、季节性警告与缓存序列化。"""
import datetime
import json
import sys
import time
import types
import unittest
from unittest import mock

from app.services import financial_report_service as frs


def _fake_snapshot(snapshot):
    """宿主没装 pandas，不能真 import stock_service；注入同接口的假模块。"""
    fake = types.ModuleType("app.services.stock_service")
    fake.stock_service = types.SimpleNamespace(
        get_fundamental_snapshot=lambda code, force_refresh=False: snapshot)
    return mock.patch.dict(sys.modules, {"app.services.stock_service": fake})


class TestFinancialReport(unittest.TestCase):
    def setUp(self):
        frs._CACHE.clear()

    def test_normalize_statements(self):
        self.assertEqual(frs.normalize_statements(None), ["income", "balance", "cash_flow"])
        self.assertEqual(frs.normalize_statements("现金流量表"), ["cash_flow"])
        self.assertEqual(frs.normalize_statements(["利润表", "balance", "利润表"]),
                         ["income", "balance"])

    def test_slice_rows_recent_and_drop_empty_columns(self):
        rows = [
            {"报告日": "20250930", "营业收入": 1.0, "无用列": None},
            {"报告日": "20260930", "营业收入": 2.0, "无用列": None},
        ]
        out = frs._slice_rows(rows, 2)
        self.assertEqual([r["report_date"] for r in out], ["2026-09-30", "2025-09-30"])
        self.assertNotIn("无用列", out[0])
        self.assertEqual(out[0]["营业收入"], 2.0)

    def test_compacted_cache_can_be_sliced_again(self):
        rows = [
            {"报告日": f"2025{i:02d}30", "营业收入": i, "全空列": None}
            for i in range(1, 11)
        ]
        compact = frs._compact_rows(rows, 3)
        self.assertEqual(len(compact), 3)
        self.assertNotIn("全空列", compact[0])
        sliced = frs._slice_rows(compact, 2)
        self.assertEqual([r["report_date"] for r in sliced], ["2025-10-30", "2025-09-30"])

    def test_yoy_uses_same_period_last_year_not_previous_quarter(self):
        snapshot = {
            "ok": True, "report_date": "2026-09-30", "roe": 9.25,
            "history": [
                {"report_date": "2026-06-30", "roe": 9.01},
                {"report_date": "2025-09-30", "roe": 13.47},
            ],
        }
        yoy = frs._yoy_compare(snapshot)
        self.assertEqual(yoy["report_date"], "2025-09-30")
        self.assertAlmostEqual(yoy["fields"]["ROE"]["delta"], -4.22)

    def test_missing_indicator_is_not_reported_as_missing_report(self):
        snapshot = {
            "ok": True, "report_date": "2026-09-30",
            "roe": 9.25, "gross_margin": float("nan"),
            "history": [{"report_date": "2025-09-30", "roe": 13.47}],
        }
        with mock.patch.object(frs, "_rows", return_value=([], None)), \
                _fake_snapshot(snapshot):
            out = frs.get_financial_report("601318.SH", statements="income")
        self.assertTrue(any("非报告缺失" in p for p in out["pending"]))
        self.assertIsNone(out["indicators"]["gross_margin"])

    def test_report_keeps_indicators_and_statements(self):
        snapshot = {"ok": True, "report_date": "2026-09-30", "roe": 12.3}
        income = [{"报告日": "20260930", "营业收入": 100.0}]
        with mock.patch.object(frs, "_rows", return_value=(income, None)), \
                _fake_snapshot(snapshot):
            out = frs.get_financial_report("601318.SH", statements="income")
        self.assertTrue(out["ok"])
        self.assertEqual(out["indicators"]["roe"], 12.3)
        self.assertEqual(out["statements"]["income"]["rows"][0]["report_date"], "2026-09-30")
        self.assertIn("累计值", out["caveat"])

    def test_disk_cache_serializes_date_cells(self):
        rows = [{"报告日": datetime.date(2026, 9, 30), "营业收入": 1.0}]
        with mock.patch("app.db.database.set_meta") as save:
            frs._save_disk("k", time.time(), rows)
        payload = json.loads(save.call_args.args[1])
        self.assertEqual(payload["rows"][0]["营业收入"], 1.0)

    def test_fetch_error_goes_pending_not_fabricated(self):
        with mock.patch.object(frs, "_rows", return_value=([], "利润表获取失败（TimeoutError）")), \
                _fake_snapshot({}):
            out = frs.get_financial_report("601318.SH", statements="income")
        self.assertFalse(out["statements"]["income"]["ok"])
        self.assertTrue(any("获取失败" in p for p in out["pending"]))


if __name__ == "__main__":
    unittest.main()
