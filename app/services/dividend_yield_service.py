"""个股股息率：从公开分红记录算 TTM 股息率，供股息池止盈档判定。

为什么单独一层
--------------
四池的「股息率跌破买入时 60%」止盈档需要 `当前股息率 / 买入时股息率`，
以前没人算，规则就一直挂在 pending。这里把这件事实计算收在一处：

  - 数据源：akshare `stock_history_dividend_detail`（新浪分红明细，免费、已装）。
    星耀 `InfoData.get_dividend` 也能拿，但容器缺 pytables，且那是付费主源的单
    worker 串行链路，不该为股息率去排行情的队。
  - 口径：`派息` 是**每 10 股派息（元）**，须 /10 才是每股；只认「实施」且
    除权除息日落在截止日往前 12 个月内的记录，预案不算。
  - 当前股息率 = 近 12 个月每股派息 / 现价；买入时股息率 = 截至建仓日的近 12 个月
    每股派息 / 持仓成本（成本是真实成交均价、未复权，正好是该用的分母）。
  - 缺数据/异常一律进 pending，不静默当 0，也不自己造数。

缓存只在**成功**时写（12 小时）：失败若也缓存，一次网络抖动会锁死半天。
内存缓存命中即返回；容器重启后从 SQLite `meta` 表恢复（分红更新频率很低，
没必要一重启就重新拉一遍外部接口）。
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

_TTL_SEC = 12 * 3600
_CACHE: Dict[str, Tuple[float, List[Dict[str, Any]], Optional[str]]] = {}
_LOCK = threading.Lock()


def _digits(code: str) -> str:
    s = "".join(ch for ch in str(code or "") if ch.isdigit())
    return s[-6:] if len(s) >= 6 else ""


def _f(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        num = float(value)
        return num if num == num and abs(num) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _date(value: Any) -> Optional[datetime.date]:
    s = str(value or "").strip()[:10]
    if not s:
        return None
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        return None


def _fetch_rows(code6: str, timeout_sec: float) -> List[Dict[str, Any]]:
    import akshare as ak  # 延迟导入：缺依赖时只影响股息率，不影响卖出主流程

    executor = ThreadPoolExecutor(max_workers=1)
    try:
        future = executor.submit(ak.stock_history_dividend_detail, code6, "分红")
        df = future.result(timeout=max(1.0, timeout_sec))
    finally:
        # 超时后不能等那个线程：等它等于没设超时
        executor.shutdown(wait=False)
    if df is None or getattr(df, "empty", True):
        raise ValueError("分红明细为空")
    return list(df.to_dict("records"))


def _cache_key(code6: str) -> str:
    return f"dividend_cache:{code6}"


def _load_disk(code6: str, now: float) -> Optional[Tuple[List[Dict[str, Any]], Optional[str]]]:
    """从 SQLite meta 恢复缓存；只认新鲜的成功记录。"""
    try:
        from ..db.database import get_meta

        raw = get_meta(_cache_key(code6))
        if not raw:
            return None
        payload = json.loads(raw)
        ts = float(payload.get("ts") or 0)
        if not (0 < now - ts < _TTL_SEC):
            return None
        rows = payload.get("rows")
        if not isinstance(rows, list) or not rows:
            return None
        return rows, payload.get("err")
    except Exception as exc:  # noqa: BLE001 - 缓存读不到就当没有，不能影响主流程
        logger.debug("dividend_cache_load_failed code=%s error=%r", code6, exc)
        return None


def _save_disk(code6: str, ts: float, rows: List[Dict[str, Any]], err: Optional[str]) -> None:
    try:
        from ..db.database import set_meta

        # akshare 的 DataFrame 里除权除息日可能是 datetime.date / NaT，
        # 直接 dumps 会抛 TypeError —— 之前缓存因此一次都没真正落库。
        set_meta(_cache_key(code6), json.dumps(
            {"ts": ts, "rows": rows, "err": err}, ensure_ascii=False, default=str)[:200000])
    except Exception as exc:  # noqa: BLE001 - 落盘失败不影响本次返回
        logger.debug("dividend_cache_save_failed code=%s error=%r", code6, exc)


def _rows(code6: str, timeout_sec: float, force: bool = False) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    now = time.time()
    if not force:
        with _LOCK:
            hit = _CACHE.get(code6)
        if hit and now - hit[0] < _TTL_SEC:
            return hit[1], hit[2]
        disk = _load_disk(code6, now)
        if disk is not None:
            with _LOCK:
                _CACHE[code6] = (now, *disk)
            return disk
    try:
        rows = _fetch_rows(code6, timeout_sec)
        err = None
    except Exception as exc:  # noqa: BLE001 - 外部源随时可能挂，失败只进 pending
        logger.warning("dividend_fetch_failed code=%s error=%r", code6, exc)
        return [], f"分红明细获取失败（{type(exc).__name__}）"
    with _LOCK:
        _CACHE[code6] = (now, rows, err)
    _save_disk(code6, now, rows, err)
    return rows, err


def _ttm_dps(rows: List[Dict[str, Any]], as_of: datetime.date) -> float:
    """截止 as_of 往前 12 个月内已实施派息的每股合计。"""
    start = as_of - datetime.timedelta(days=365)
    total = 0.0
    for row in rows:
        if str(row.get("进度") or "").strip() != "实施":
            continue
        ex = _date(row.get("除权除息日")) or _date(row.get("股权登记日"))
        if ex is None or not (start < ex <= as_of):
            continue
        cash = _f(row.get("派息"))
        if cash is not None and cash > 0:
            total += cash / 10.0  # akshare/新浪口径：每 10 股派息元数
    return total


def get_dividend_yield(
    code: str,
    price: Optional[float] = None,
    cost: Optional[float] = None,
    entry_date: Optional[str] = None,
    timeout_sec: float = 6.0,
    force: bool = False,
) -> Dict[str, Any]:
    """返回 {current_yield_pct, buy_yield_pct, ratio, ...}；拿不到就 pending。

    `ratio` 就是 `allocation_service.take_profit_plan` 需要的
    `dividend_yield_ratio`——只有两个股息率都算得出时才给值。
    """
    code6 = _digits(code)
    out: Dict[str, Any] = {
        "ok": False, "code": code6 or str(code or ""),
        "current_yield_pct": None, "buy_yield_pct": None,
        "ttm_dps": None, "buy_ttm_dps": None,
        "ratio": None, "source": "akshare.stock_history_dividend_detail",
        "pending": [], "as_of": datetime.date.today().isoformat(),
    }
    if not code6:
        out["pending"].append("代码无法解析，跳过股息率")
        return out

    rows, err = _rows(code6, timeout_sec, force=force)
    if err:
        out["pending"].append(err)
        return out
    if not rows:
        out["pending"].append("分红明细为空，未判定")
        return out
    if not any("派息" in r for r in rows):
        out["pending"].append("分红明细缺派息字段，未判定")
        return out

    today = datetime.date.today()
    ttm = _ttm_dps(rows, today)
    out["ttm_dps"] = round(ttm, 4)
    px = _f(price)
    if px is None or px <= 0:
        out["pending"].append("缺现价，未判定当前股息率")
    elif ttm <= 0:
        out["pending"].append("近 12 个月无已实施现金分红")
    else:
        out["current_yield_pct"] = round(ttm / px * 100.0, 3)

    bought = _date(entry_date)
    buy_cost = _f(cost)
    if bought is None:
        out["pending"].append("缺建仓日期，未判定买入时股息率")
    elif buy_cost is None or buy_cost <= 0:
        out["pending"].append("缺持仓成本，未判定买入时股息率")
    else:
        buy_ttm = _ttm_dps(rows, bought)
        out["buy_ttm_dps"] = round(buy_ttm, 4)
        if buy_ttm > 0:
            out["buy_yield_pct"] = round(buy_ttm / buy_cost * 100.0, 3)
        else:
            out["pending"].append("建仓时近 12 个月无现金分红，比值不可比")

    cur, buy = out["current_yield_pct"], out["buy_yield_pct"]
    if cur is not None and buy is not None and buy > 0:
        out["ratio"] = round(cur / buy, 4)
        out["ok"] = True
    return out
