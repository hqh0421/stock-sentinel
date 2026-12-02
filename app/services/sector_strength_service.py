"""板块强度摘要：行业/概念涨幅榜 + 行业资金流榜。

纪律：akshare 延迟导入；任何一项失败只标不可用，不影响其它项；
只陈述榜单事实，不给“买哪个板块”的结论。
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger("app.sector_strength")

_TTL_SECONDS = 300


def _ak():
    import akshare as ak  # noqa: PLC0415
    return ak


def _s(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() == "nan" else text


def _num(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    text = _s(value).replace("%", "").replace(",", "")
    try:
        fv = float(text)
    except (TypeError, ValueError):
        return None
    return fv if fv == fv else None


def _pick(row: Dict[str, Any], aliases: List[str]) -> Any:
    mapping = {_s(k): v for k, v in row.items()}
    for alias in aliases:
        if alias in mapping and mapping[alias] not in (None, ""):
            return mapping[alias]
    return None


def _records(df: Any) -> List[Dict[str, Any]]:
    if df is None:
        return []
    try:
        return [row for row in df.to_dict("records") if isinstance(row, dict)]
    except Exception:  # noqa: BLE001
        return []


def _fail(reason: str) -> Dict[str, Any]:
    return {"ok": False, "reason": reason, "summary": reason}


class SectorStrengthService:
    def __init__(self) -> None:
        self._cache: Optional[Dict[str, Any]] = None
        self._cached_at: float = 0.0

    def get_sector_strength(self, force: bool = False, limit: int = 5) -> Dict[str, Any]:
        now = time.monotonic()
        if not force and self._cache is not None and now - self._cached_at < _TTL_SECONDS:
            return self._cache

        limit = max(1, min(int(limit or 5), 10))
        unavailable: List[str] = []
        industry = self._fetch_board("industry", "行业板块")
        if industry is None:
            unavailable.append("行业涨幅榜")
        concept = self._fetch_board("concept", "概念板块")
        if concept is None:
            unavailable.append("概念涨幅榜")
        flow = self._fetch_flow()
        if flow is None:
            unavailable.append("行业资金流榜")

        if industry is None and concept is None and flow is None:
            result = _fail("板块数据不可用：" + "、".join(unavailable))
            self._cache = result
            self._cached_at = now
            return result

        industry_top = (industry or [])[:limit]
        concept_top = (concept or [])[:limit]
        flow_top = (flow or [])[:limit]
        lines = ["板块强度摘要（仅陈述榜单，不构成买卖建议）："]
        lines.append("- 行业涨幅：" + "、".join(
            f"{r['name']} {r['pct']:.2f}%" for r in industry_top
        ) if industry_top else "- 行业涨幅：不可用")
        lines.append("- 概念涨幅：" + "、".join(
            f"{r['name']} {r['pct']:.2f}%" for r in concept_top
        ) if concept_top else "- 概念涨幅：不可用")
        lines.append("- 行业资金净流入：" + "、".join(
            f"{r['name']} {r['net']:.2f}亿" for r in flow_top
        ) if flow_top else "- 行业资金净流入：不可用")
        if unavailable:
            lines.append("- 不可用项：" + "、".join(unavailable))

        result = {
            "ok": True,
            "industry_top": industry_top,
            "concept_top": concept_top,
            "flow_top": flow_top,
            "unavailable": unavailable,
            "summary": "\n".join(lines),
            "notes": ["涨幅榜与资金榜可能不一致，需分别查看"],
        }
        self._cache = result
        self._cached_at = now
        return result

    def _fetch_board(self, kind: str, label: str) -> Optional[List[Dict[str, Any]]]:
        try:
            ak = _ak()
            df = ak.stock_board_industry_name_em() if kind == "industry" else ak.stock_board_concept_name_em()
        except ImportError:
            logger.info("sector_board_unavailable label=%s reason=akshare_missing", label)
            return None
        except Exception as exc:  # noqa: BLE001
            logger.info("sector_board_unavailable label=%s error=%r", label, exc)
            return None
        out: List[Dict[str, Any]] = []
        for row in _records(df):
            name = _s(_pick(row, ["板块名称", "行业名称", "概念名称", "名称"]))
            pct = _num(_pick(row, ["涨跌幅", "涨幅", "板块涨跌幅"]))
            if not name or pct is None:
                continue
            out.append({"name": name, "pct": round(pct, 4)})
        out.sort(key=lambda r: r["pct"], reverse=True)
        return out or None

    def _fetch_flow(self) -> Optional[List[Dict[str, Any]]]:
        try:
            df = _ak().stock_sector_fund_flow_rank(indicator="今日", sector_type="行业资金流")
        except ImportError:
            logger.info("sector_flow_unavailable reason=akshare_missing")
            return None
        except Exception as exc:  # noqa: BLE001
            logger.info("sector_flow_unavailable error=%r", exc)
            return None
        out: List[Dict[str, Any]] = []
        for row in _records(df):
            name = _s(_pick(row, ["名称", "行业名称", "板块名称"]))
            net = _num(_pick(row, ["今日主力净流入-净额", "主力净流入", "净流入", "净额"]))
            if not name or net is None:
                continue
            # akshare 金额单位通常是元；摘要统一转成亿
            out.append({"name": name, "net": round(net / 1e8, 4)})
        out.sort(key=lambda r: r["net"], reverse=True)
        return out or None


sector_strength_service = SectorStrengthService()
