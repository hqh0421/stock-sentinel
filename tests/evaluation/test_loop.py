"""Agent 评测闭环回归：冻结、隔离、账本结算、报告。"""
from __future__ import annotations

import unittest

from tests import assert_isolated

from app.agent import execute_tool
from app.db import database, store
from app.evaluation import service as eval_service
from app.evaluation.scenario import EVAL_SCENARIO, FORBIDDEN_TOOL_NAMES


class AgentEvalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        assert_isolated()
        database.init_db(force=True)
        cls.uid = store.create_user(
            username="agent_eval_user",
            salt="s",
            password_hash="p",
            display_name="评测用户",
            created_at="2026-12-01 00:00:00",
        )

    def _freeze(self, headline: str = "观察为主") -> dict:
        return eval_service.freeze_case(
            user_id=self.uid,
            question="600519 现在能不能加仓？",
            as_of="2026-11-20",
            answer={"headline": headline, "items": []},
            events=[{"type": "done", "ok": True}],
            context={"code": "600519"},
            model="test-model",
        )

    def test_freeze_case_stores_hash_and_answer(self) -> None:
        case = self._freeze()
        self.assertEqual(len(case["answer_hash"]), 64)
        self.assertEqual(case["as_of"], "2026-11-20")
        self.assertEqual(case["answer"]["headline"], "观察为主")
        self.assertEqual(case["input_hash"], eval_service.input_digest(
            "600519 现在能不能加仓？", "2026-11-20", {"code": "600519"}
        ))

    def test_ledger_settlement_matches_case_id(self) -> None:
        case = self._freeze("按纪律减仓")
        trade = {
            "id": f"TEVAL{case['id']}",
            "created_at": "2026-11-21 10:00:00",
            "trade_date": "2026-11-21",
            "secID": "600519.SH",
            "side": "sell",
            "shares": 100,
            "price": 1500.0,
            "realized_pnl": 123.45,
            "note": f"eval_case_id={case['id']} | 评测执行",
        }
        store.replace_trades(self.uid, [trade])
        result = eval_service.settle_case(self.uid, int(case["id"]), source="ledger")
        self.assertTrue(result["executable"])
        self.assertTrue(result["hit"])
        self.assertTrue(result["rule_compliant"])
        self.assertEqual(result["realized_pnl"], 123.45)
        self.assertEqual(len(result["detail"]["matched_trades"]), 1)

    def test_replay_settlement_uses_excess_return(self) -> None:
        case = self._freeze("历史盲测")
        result = eval_service.settle_case(
            self.uid, int(case["id"]), source="replay",
            future_return=3.2, benchmark_return=1.0,
        )
        self.assertTrue(result["hit"])
        self.assertAlmostEqual(result["score"], 2.2, places=4)

    def test_report_counts_only_settled_cases(self) -> None:
        self._freeze("未结算")
        case = self._freeze("已结算")
        eval_service.settle_case(
            self.uid, int(case["id"]), source="market", future_return=-1.5, benchmark_return=0.5,
        )
        report = eval_service.report(self.uid)
        self.assertGreaterEqual(report["total_cases"], 2)
        self.assertGreaterEqual(report["settled_cases"], 1)
        self.assertIsNotNone(report["avg_score"])

    def test_eval_scenario_has_no_outcome_or_write_tools(self) -> None:
        tools = set(EVAL_SCENARIO["tools"])
        self.assertIn("get_eval_clock", tools)
        self.assertIn("get_eval_kline", tools)
        self.assertFalse(tools & FORBIDDEN_TOOL_NAMES)

    def test_eval_tools_require_as_of(self) -> None:
        result = execute_tool("get_eval_clock", {})
        self.assertFalse(result.get("ok", True))
        self.assertIn("as_of", str(result.get("text") or ""))


if __name__ == "__main__":
    unittest.main()
