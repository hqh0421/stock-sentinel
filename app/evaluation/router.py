"""评测 API：独立于普通 Agent 对话路由，便于隔离权限与后续拆分部署。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException

from ..agent import agent_runtime
from ..core.context import resolve_user_id
from .scenario import EVAL_SCENARIO
from . import service

router = APIRouter(prefix="/api/agent/eval", tags=["agent-eval"])


def _eval_user_id() -> int:
    uid = resolve_user_id()
    if not uid:
        raise HTTPException(status_code=401, detail="评测接口需要登录")
    return int(uid)


@router.post("/run")
def eval_run(payload: Dict[str, Any] = Body(default_factory=dict)) -> Dict[str, Any]:
    """盲测运行：强制 eval 场景，生成后立即冻结答案。Agent 看不到成交/账本结果。"""
    question = str(payload.get("question") or "").strip()
    as_of = str(payload.get("as_of") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question 不能为空")
    if not as_of:
        raise HTTPException(status_code=400, detail="as_of 不能为空，盲测禁止使用真实当前时间")
    uid = _eval_user_id()

    ctx = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    ctx["as_of"] = as_of
    events: List[Dict[str, Any]] = []
    answer: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    stats: Dict[str, Any] = {}
    for event in agent_runtime.run(question, scenario=EVAL_SCENARIO["id"], context=ctx):
        events.append(event)
        etype = event.get("type")
        if etype == "answer":
            answer = event.get("answer")
        elif etype == "error":
            error = event.get("message")
        elif etype == "done":
            stats = {k: event.get(k) for k in ("steps", "tools", "elapsed", "ok", "model")}

    if not answer:
        raise HTTPException(status_code=502, detail=error or "评测运行未产生答案")

    try:
        case = service.freeze_case(
            user_id=uid,
            question=question,
            as_of=as_of,
            answer=answer,
            events=events,
            context=ctx,
            model=str(stats.get("model") or ""),
            valid_until=str(payload.get("valid_until") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "case": case, "answer": answer, "stats": stats}


@router.post("/cases/{case_id}/settle")
def eval_settle(
    case_id: int,
    payload: Dict[str, Any] = Body(default_factory=dict),
) -> Dict[str, Any]:
    """独立揭盲：ledger 从本地成交台账取数；market/replay 用回放结果取数。"""
    try:
        return service.settle_case(
            user_id=_eval_user_id(),
            case_id=case_id,
            source=str(payload.get("source") or "ledger"),
            future_return=payload.get("future_return"),
            benchmark_return=payload.get("benchmark_return"),
            detail=payload.get("detail") if isinstance(payload.get("detail"), dict) else None,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/report")
def eval_report(limit: int = 200) -> Dict[str, Any]:
    return service.report(_eval_user_id(), limit)
