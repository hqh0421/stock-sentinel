"""评测服务：生成时冻结，判卷时独立揭盲。

设计约束
--------
- 生成侧只写 ``agent_eval_cases``，不写结果；
- 判卷侧只写 ``agent_eval_outcomes``，不改冻结答案；
- ledger 结算从本地交易台账读取（台账可由同花顺投资账本 MCP 同步），生成侧 Agent 无权读取该表。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from typing import Any, Dict, List, Optional

from ..db import store

PROMPT_VERSION = "eval_prompt_v1"
EVALUATOR_VERSION = "agent_eval_v1"


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _sha256(value: Any) -> str:
    return hashlib.sha256(_dumps(value).encode("utf-8")).hexdigest()


def _num(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def input_digest(question: str, as_of: str, context: Optional[Dict[str, Any]] = None) -> str:
    return _sha256({"question": question, "as_of": as_of, "context": context or {}})


def answer_digest(answer: Dict[str, Any], events: Optional[List[Dict[str, Any]]] = None) -> str:
    return _sha256({"answer": answer or {}, "events": events or []})


def freeze_case(
    user_id: int,
    question: str,
    as_of: str,
    answer: Dict[str, Any],
    events: Optional[List[Dict[str, Any]]] = None,
    context: Optional[Dict[str, Any]] = None,
    model: str = "",
    valid_until: str = "",
) -> Dict[str, Any]:
    """冻结一次评测答案。写入后没有任何更新接口，防止事后改答案。"""
    question = str(question or "").strip()
    as_of = str(as_of or "").strip()
    if not question:
        raise ValueError("question 不能为空")
    if not as_of:
        raise ValueError("as_of 不能为空")
    if not isinstance(answer, dict) or not answer:
        raise ValueError("answer 不能为空")

    case_id = store.add_agent_eval_case(
        user_id=user_id,
        as_of=as_of,
        question=question,
        answer=answer,
        answer_hash=answer_digest(answer, events),
        input_hash=input_digest(question, as_of, context),
        events=events,
        context=context,
        scenario="eval",
        model=model,
        prompt_version=PROMPT_VERSION,
        code_commit=os.environ.get("GIT_COMMIT", ""),
        valid_until=valid_until,
        created_at=_now(),
    )
    case = store.get_agent_eval_case(user_id, case_id)
    if not case:
        raise RuntimeError("评测冻结失败")
    return case


def settle_case(
    user_id: int,
    case_id: int,
    source: str = "ledger",
    future_return: Any = None,
    benchmark_return: Any = None,
    detail: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """揭盲结算。source=ledger 读本地成交台账；source=market/replay 用回放结果。"""
    case = store.get_agent_eval_case(user_id, case_id)
    if not case:
        raise LookupError("评测案例不存在")
    source = str(source or "ledger").strip().lower()
    payload: Dict[str, Any] = dict(detail or {})
    future = _num(future_return)
    benchmark = _num(benchmark_return)
    realized: Optional[float] = None
    hit: Optional[bool] = None
    executable = False
    rule_compliant = True
    score: Optional[float] = None

    if source == "ledger":
        marker = f"eval_case_id={case_id}"
        matched = [
            row for row in store.list_trades(user_id, limit=5000)
            if marker in str(row.get("note") or "")
            or str(row.get("eval_case_id") or "") == str(case_id)
        ]
        pnls = [_num(row.get("realized_pnl")) for row in matched]
        pnls = [value for value in pnls if value is not None]
        realized = round(sum(pnls), 2) if pnls else None
        executable = bool(matched)
        rule_compliant = not any(row.get("rule_override") for row in matched)
        hit = None if realized is None else realized > 0
        score = realized
        payload["matched_trades"] = [
            {
                "id": row.get("id"),
                "side": row.get("side"),
                "secID": row.get("secID"),
                "realized_pnl": row.get("realized_pnl"),
            }
            for row in matched
        ]
    elif source in ("market", "replay"):
        executable = future is not None
        hit = None if future is None else future > 0
        score = None if future is None else future - (benchmark or 0.0)
        payload["future_return"] = future
        payload["benchmark_return"] = benchmark
    else:
        raise ValueError("source 只能是 ledger / market / replay")

    store.upsert_agent_eval_outcome(
        case_id=int(case_id),
        source=source,
        realized_pnl=realized,
        future_return=future,
        benchmark_return=benchmark,
        hit=hit,
        executable=executable,
        rule_compliant=rule_compliant,
        score=score,
        detail=payload,
        evaluator_version=EVALUATOR_VERSION,
        created_at=_now(),
    )
    return {
        "case_id": int(case_id),
        "source": source,
        "realized_pnl": realized,
        "future_return": future,
        "benchmark_return": benchmark,
        "hit": hit,
        "executable": executable,
        "rule_compliant": rule_compliant,
        "score": score,
        "detail": payload,
        "evaluator_version": EVALUATOR_VERSION,
    }


def report(user_id: int, limit: int = 200) -> Dict[str, Any]:
    cases = store.list_agent_eval_cases(user_id, limit)
    outcomes = store.list_agent_eval_outcomes(user_id, limit)
    by_case = {int(row["case_id"]): row for row in outcomes}
    settled = [by_case[int(row["id"])] for row in cases if int(row["id"]) in by_case]
    hits = [bool(row["hit"]) for row in settled if row.get("hit") is not None]
    pnls = [_num(row.get("realized_pnl")) for row in settled]
    pnls = [value for value in pnls if value is not None]
    scores = [_num(row.get("score")) for row in settled]
    scores = [value for value in scores if value is not None]
    compliant = [bool(row.get("rule_compliant")) for row in settled]

    def avg(values: List[float]) -> Optional[float]:
        return round(sum(values) / len(values), 4) if values else None

    return {
        "ok": True,
        "total_cases": len(cases),
        "settled_cases": len(settled),
        "hit_rate": round(sum(hits) / len(hits), 4) if hits else None,
        "realized_pnl": round(sum(pnls), 2) if pnls else None,
        "avg_realized_pnl": avg(pnls),
        "avg_score": avg(scores),
        "rule_compliant_rate": round(sum(compliant) / len(compliant), 4) if compliant else None,
        "hint": "样本量小于 30 时只看流程是否闭环，不要据此判断策略效果。",
    }
