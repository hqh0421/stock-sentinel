"""财报工具的数据层：关键指标快照 + 利润表/资产负债表/现金流量表。

两条口径必须分开
----------------
1. **关键指标**：`stock_service.get_fundamental_snapshot()`（akshare 新浪财务指标），
   已是 3 天磁盘缓存，字段少、适合直接判好坏（ROE / 增速 / 毛利率 / 现金流）。
2. **三大报表**：`ak.stock_financial_report_sina(stock, symbol)`，同样来自新浪，
   免费可用（星耀的 `get_income` 等也能下，但容器缺 pytables）。列非常多，
   工具层只回最近若干报告期、且只保留非空列，避免把 90 期全塞进上下文。

⚠️ 季节性：Q1/Q3 的 ROE、净利率是**年初至今累计值**，不是单季；
   判断好坏要跟**去年同期同一报告期**比，不能拿三季报累计跟年报比。
   这条随工具输出一起给 agent，而不是写在提示词里靠记性。
"""

from __future__ import annotations

import datetime
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_TTL_SEC = 3 * 86400
_CACHE: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
_LOCK = threading.Lock()
_STATEMENTS = {
    "income": "利润表",
    "balance": "资产负债表",
    "cash_flow": "现金流量表",
}
_SEASONALITY_CAVEAT = (
    "Q1/Q3 的 ROE、净利率等是年初至今累计值，不是单季；对比要用去年同期同一报告期，"
    "不能拿三季报累计跟年报比。ToG/工程/软件类收入回款集中 Q4，三季报差不能直接判全年差。"
)
_YOY_FIELDS = {
    "roe": "ROE", "rev_growth": "营收增速", "profit_growth": "净利增速",
    "gross_margin": "毛利率", "net_margin": "净利率", "eps": "EPS",
    "ocf_to_profit": "经营现金流/净利", "debt_ratio": "资产负债率",
}


def _yoy_compare(snapshot: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """找历史里「同一报告期、上一年」那一行，避免拿 Q3 累计去比 Q2。"""
    latest = str(snapshot.get("report_date") or "")
    if len(latest) < 10:
        return None
    target = f"{int(latest[:4]) - 1}{latest[4:]}"
    row = next((h for h in (snapshot.get("history") or [])
                if str(h.get("report_date") or "") == target), None)
    if not row:
        return None
    fields: Dict[str, Dict[str, float]] = {}
    for key, label in _YOY_FIELDS.items():
        cur, prev = snapshot.get(key), row.get(key)
        if cur is not None and prev is not None and cur == cur and prev == prev:
            fields[label] = {"current": cur, "previous": prev,
                             "delta": round(float(cur) - float(prev), 4)}
    return {"report_date": target, "fields": fields}


def normalize_statements(value: Any) -> List[str]:
    if value is None:
        return list(_STATEMENTS)
    if isinstance(value, str):
        value = [value]
    out: List[str] = []
    for item in value or []:
        key = str(item or "").strip().lower()
        if key in ("income", "利润表", "profit"):
            key = "income"
        elif key in ("balance", "资产负债表"):
            key = "balance"
        elif key in ("cash", "cashflow", "cash_flow", "现金流量表"):
            key = "cash_flow"
        if key in _STATEMENTS and key not in out:
            out.append(key)
    return out or list(_STATEMENTS)


def _sina_symbol(code: str) -> str:
    from ..core.secid import split_secid

    parts = split_secid(code)
    return f"{parts['market']}{parts['digits']}"


def _clean_nan(value: Any) -> Any:
    """NaN 不是「0」也不是有效数，直接转成 None 交给上层显示「未披露」。"""
    if isinstance(value, dict):
        return {k: _clean_nan(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_nan(v) for v in value]
    if isinstance(value, float) and value != value:
        return None
    return value


def _report_date(value: Any) -> str:
    s = str(value or "").strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    if len(s) >= 10:
        return s[:10]
    return s


def _fetch_rows(sina_code: str, label: str, timeout_sec: float) -> List[Dict[str, Any]]:
    import akshare as ak

    executor = ThreadPoolExecutor(max_workers=1)
    try:
        future = executor.submit(ak.stock_financial_report_sina, sina_code, label)
        df = future.result(timeout=max(1.0, timeout_sec))
    finally:
        executor.shutdown(wait=False)
    if df is None or getattr(df, "empty", True):
        raise ValueError("三大报表为空")
    return list(df.to_dict("records"))


def _cache_key(sina_code: str, label: str) -> str:
    return f"fin_report:{sina_code}:{label}"


def _load_disk(key: str, now: float) -> Optional[List[Dict[str, Any]]]:
    try:
        from ..db.database import get_meta

        raw = get_meta(key)
        if not raw:
            return None
        payload = json.loads(raw)
        if not (0 < now - float(payload.get("ts") or 0) < _TTL_SEC):
            return None
        rows = payload.get("rows")
        return rows if isinstance(rows, list) and rows else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("fin_report_cache_load_failed key=%s error=%r", key, exc)
        return None


def _save_disk(key: str, ts: float, rows: List[Dict[str, Any]]) -> None:
    try:
        from ..db.database import set_meta

        # akshare 单元格可能是 date/NaT/numpy 类型，default=str 必须有
        set_meta(key, json.dumps({"ts": ts, "rows": rows}, ensure_ascii=False,
                                 default=str)[:1000000])
    except Exception as exc:  # noqa: BLE001
        logger.debug("fin_report_cache_save_failed key=%s error=%r", key, exc)


def _rows(sina_code: str, label: str, timeout_sec: float, force: bool = False
          ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    key = _cache_key(sina_code, label)
    now = time.time()
    if not force:
        with _LOCK:
            hit = _CACHE.get(key)
        if hit and now - hit[0] < _TTL_SEC:
            return hit[1], None
        disk = _load_disk(key, now)
        if disk is not None:
            with _LOCK:
                _CACHE[key] = (now, disk)
            return disk, None
    try:
        rows = _fetch_rows(sina_code, label, timeout_sec)
    except Exception as exc:  # noqa: BLE001
        logger.warning("fin_report_fetch_failed code=%s label=%s error=%r", sina_code, label, exc)
        return [], f"{label}获取失败（{type(exc).__name__}）"
    compact = _compact_rows(rows)
    with _LOCK:
        _CACHE[key] = (now, compact)
    _save_disk(key, now, compact)
    return compact, None


def _date_key(row: Dict[str, Any]) -> str:
    return str(row.get("报告日") or row.get("report_date") or "").strip()


def _has_value(row: Dict[str, Any], key: str) -> bool:
    v = row.get(key)
    return v is not None and v != "" and v == v  # NaN 不算非空


def _compact_rows(rows: List[Dict[str, Any]], max_periods: int = 6) -> List[Dict[str, Any]]:
    """缓存前先瘦身：只留最近 8 期与非空列。

    三表原始有 90 期 × 上百列，整份塞进 meta 会被截断，下次读回来 JSON
    解析失败——表现为「重启后资产负债表缓存丢失」。
    """
    ordered = sorted([r for r in rows if _date_key(r)], key=_date_key, reverse=True)[:max_periods]
    if not ordered:
        return []
    keep = [k for k in ordered[0] if k in ("报告日", "report_date") or any(_has_value(r, k) for r in ordered)]
    return [{k: r.get(k) for k in keep if _has_value(r, k) or k in ("报告日", "report_date")}
            for r in ordered]


def _slice_rows(rows: List[Dict[str, Any]], periods: int) -> List[Dict[str, Any]]:
    """只回最近 N 期、且只保留这些期里非空过的列。"""
    ordered = sorted([r for r in rows if _date_key(r)], key=_date_key, reverse=True)[:max(1, int(periods))]
    if not ordered:
        return []
    keep = [k for k in ordered[0]
            if k in ("报告日", "report_date") or any(_has_value(r, k) for r in ordered)]
    out: List[Dict[str, Any]] = []
    for row in ordered:
        item: Dict[str, Any] = {}
        for k in keep:
            v = row.get(k)
            if k in ("报告日", "report_date"):
                item["report_date"] = _report_date(v)
            elif _has_value(row, k):
                item[k] = v
        out.append(item)
    return out


def get_financial_report(
    code: str,
    statements: Any = None,
    periods: int = 4,
    force: bool = False,
    timeout_sec: float = 15.0,
) -> Dict[str, Any]:
    """返回 {indicators, statements, caveat, pending}；报表只取最近 periods 期。"""
    out: Dict[str, Any] = {
        "ok": False, "code": str(code or ""), "indicators": {}, "yoy": None,
        "statements": {}, "caveat": _SEASONALITY_CAVEAT,
        "pending": [], "source": "akshare.stock_financial_report_sina + 财务指标快照",
    }
    try:
        sina_code = _sina_symbol(code)
    except ValueError as exc:
        out["pending"].append(str(exc))
        return out
    out["code"] = sina_code

    # 关键指标复用现有 3 天缓存，不另造一套
    try:
        from .stock_service import stock_service

        snapshot = stock_service.get_fundamental_snapshot(sina_code, force_refresh=force) or {}
        out["yoy"] = _yoy_compare(snapshot)
        missing = [label for key, label in _YOY_FIELDS.items()
                   if isinstance(snapshot.get(key), float) and snapshot[key] != snapshot[key]]
        out["indicators"] = _clean_nan(snapshot)
        if missing:
            # 中国平安等保险公司：新浪指标表根本没有「主营业务收入/毛利率」口径。
            # 报告是出了的，别让用户以为财报没拿到。
            out["pending"].append("指标源未披露：" + "、".join(missing) + "（三季报已出，非报告缺失）")
        if not snapshot.get("ok"):
            out["pending"].append("关键指标快照暂不可用")
    except Exception as exc:  # noqa: BLE001
        logger.warning("fin_report_indicators_failed code=%s error=%r", sina_code, exc)
        out["pending"].append(f"关键指标获取失败（{type(exc).__name__}）")

    for key in normalize_statements(statements):
        label = _STATEMENTS[key]
        rows, err = _rows(sina_code, label, timeout_sec, force=force)
        if err:
            out["statements"][key] = {"ok": False, "rows": [], "label": label, "error": err}
            out["pending"].append(err)
            continue
        sliced = _slice_rows(rows, periods)
        out["statements"][key] = {
            "ok": bool(sliced), "label": label, "rows": sliced,
            "report_dates": [r.get("report_date") for r in sliced],
        }
        if not sliced:
            out["pending"].append(f"{label}无可解析报告期")

    out["ok"] = bool(out["indicators"]) or any(
        (s or {}).get("ok") for s in out["statements"].values()
    )
    return out
