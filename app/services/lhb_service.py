"""龙虎榜 / 个股人气 / 昨日涨停池：盘后横截面数据。

为什么单独一层
--------------
`sentiment_service` 已经覆盖「涨停家数、连板高度、炸板率」这类**全市场温度**，
但缺三块横截面明细，而它们恰好是判断「资金在买谁、情绪在炒什么」的直接证据：

1. 龙虎榜（``stock_lhb_detail_em``）：谁上榜、净买/净卖多少、机构还是游资、
   以及**上榜后 1/2/5/10 日表现**——后者可直接喂给回测做「上榜是否有效」的验证。
2. 个股人气榜（``stock_hot_rank_em``）：东财人气排名，反映散户关注度迁移。
3. 昨日涨停池（``stock_zt_pool_previous_em``）：昨日涨停股今日的晋级/断板，
   是判断「接力是否延续」的关键，比单看今日涨停家数更早一步。

数据源
------
全部走 akshare 的东方财富（``_em`` 后缀）接口，与现有行情链路同源同口径。
**刻意不引入第三方 SDK**：zzshare 之类的聚合包本质是转发自己的服务器，
口径不可控、随时可能限流或变更；这些数据 akshare 本来就有。

纪律
----
- 所有对外方法**不抛异常**，取不到返回 ``ok=False`` 并带 ``reason``。
- 龙虎榜/昨日涨停池按日期缓存（历史不变）；人气榜按 TTL 缓存（实时性强）。
- akshare 未安装时模块仍可导入（延迟导入），只在调用时降级。
"""

from __future__ import annotations

import datetime
import logging
import time
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("app.lhb")

_REASON_LABEL = {
    "lhb": "龙虎榜",
    "hot": "个股人气榜",
    "prev_zt": "昨日涨停池",
}

# 人气榜是实时数据，缓存 5 分钟；日频数据按日期永久缓存。
_HOT_TTL_SECONDS = 300


def _f(value: Any) -> Optional[float]:
    """安全转 float，NaN/空串/None 一律返回 None。"""
    if value is None or value == "":
        return None
    try:
        fv = float(value)
    except (TypeError, ValueError):
        return None
    return fv if fv == fv else None


def _s(value: Any) -> str:
    """安全转字符串，NaN 返回空串。"""
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() == "nan" else text


def _norm_code(value: Any) -> str:
    """把 SZ002242 / 002242.SZ / 002242 统一成 6 位数字代码。"""
    text = _s(value).upper()
    for prefix in ("SH", "SZ", "BJ"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if "." in text:
        text = text.split(".", 1)[0]
    return text


def _ak():
    """延迟导入 akshare：宿主机没装时模块仍可导入，调用方捕获 ImportError。"""
    import akshare as ak  # noqa: PLC0415
    return ak


def _neg_streak(rows: List[Dict[str, Any]]) -> int:
    """从最新往前数连续主力净流出的天数；rows 需按「新→旧」排列。"""
    streak = 0
    for row in rows:
        value = _f(row.get("main_net_in"))
        if value is None or value >= 0:
            break
        streak += 1
    return streak


class LhbService:
    """龙虎榜 / 人气榜 / 昨日涨停池。"""

    def __init__(self) -> None:
        # 日频数据：key -> (payload, 缓存时间)；历史不变，按日期键缓存即可
        self._daily_cache: Dict[str, Dict[str, Any]] = {}
        # 实时数据：单键 + TTL
        self._hot_cache: Optional[Dict[str, Any]] = None
        self._hot_cached_at: float = 0.0
        # 个股三件套：code -> (payload, cached_at)，5 分钟 TTL
        self._stock_cache: Dict[str, Any] = {}

    # ------------------------------------------------------------------
    # 龙虎榜
    # ------------------------------------------------------------------
    def get_lhb(self, date: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
        """龙虎榜明细。date 形如 2026-11-27，默认取最近一个有数据的交易日。"""
        cache_key = date or "latest"
        if not force and cache_key in self._daily_cache:
            return self._daily_cache[cache_key]

        def fetch(day: str):
            ak = _ak()
            return ak.stock_lhb_detail_em(start_date=day.replace("-", ""), end_date=day.replace("-", ""))

        result, as_of = self._fetch_with_fallback(fetch, date, lookback=5)
        if result is None:
            return self._fail("龙虎榜", "近 5 个交易日均取不到龙虎榜数据（盘后才有，或源不可用）")

        items = [self._normalize_lhb_row(row) for _, row in result.iterrows()]
        items = [x for x in items if x.get("code")]
        if not items:
            return self._fail("龙虎榜", f"{as_of} 的龙虎榜为空")

        # 按净买额排序，分出净买/净卖前几，供文字摘要使用
        ranked = sorted(items, key=lambda x: (x.get("net_buy") or 0.0), reverse=True)
        top_buy = ranked[:5]
        top_sell = ranked[-5:][::-1]
        net_positive = sum(1 for x in items if (x.get("net_buy") or 0) > 0)

        payload = {
            "ok": True,
            "as_of": as_of,
            "count": len(items),
            "net_buy_count": net_positive,
            "items": items,
            "top_buy": top_buy,
            "top_sell": top_sell,
            "summary": self._lhb_summary(items, top_buy, top_sell, net_positive, as_of),
            "notes": ["数据源：东方财富龙虎榜（盘后公布）", "含上榜后 1/2/5/10 日表现，可用于验证上榜有效性"],
        }
        self._daily_cache[cache_key] = payload
        return payload

    # ------------------------------------------------------------------
    # 个股人气榜
    # ------------------------------------------------------------------
    def get_hot_rank(self, force: bool = False) -> Dict[str, Any]:
        """东财个股人气榜（实时，Top 100）。TTL 5 分钟。"""
        now = time.monotonic()
        if not force and self._hot_cache is not None and (now - self._hot_cached_at) < _HOT_TTL_SECONDS:
            return self._hot_cache
        try:
            ak = _ak()
            df = ak.stock_hot_rank_em()
        except ImportError:
            return self._fail("个股人气榜", "akshare 未安装，人气榜不可用")
        except Exception as exc:  # noqa: BLE001
            logger.warning("hot_rank_failed error=%r", exc)
            return self._fail("个股人气榜", f"人气榜获取失败：{type(exc).__name__}")

        if df is None or len(df) == 0:
            return self._fail("个股人气榜", "人气榜返回空")

        items: List[Dict[str, Any]] = []
        for _, row in df.iterrows():
            items.append({
                "rank": int(_f(row.get("当前排名")) or 0),
                "code": _norm_code(row.get("代码")),
                "name": _s(row.get("股票名称")),
                "price": _f(row.get("最新价")),
                "pct_chg": _f(row.get("涨跌幅")),
            })

        payload = {
            "ok": True,
            "as_of": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "count": len(items),
            "items": items,
            "summary": self._hot_summary(items),
            "notes": ["数据源：东方财富个股人气榜（实时，5 分钟缓存）"],
        }
        self._hot_cache = payload
        self._hot_cached_at = now
        return payload

    # ------------------------------------------------------------------
    # 昨日涨停池
    # ------------------------------------------------------------------
    def get_prev_limit_up(self, date: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
        """昨日涨停股今日表现（连板晋级/断板），用于判断接力是否延续。"""
        cache_key = "prevzt:" + (date or "latest")
        if not force and cache_key in self._daily_cache:
            return self._daily_cache[cache_key]

        def fetch(day: str):
            ak = _ak()
            return ak.stock_zt_pool_previous_em(date=day.replace("-", ""))

        result, as_of = self._fetch_with_fallback(fetch, date, lookback=5)
        if result is None:
            return self._fail("昨日涨停池", "近 5 个交易日均取不到昨日涨停池数据")

        items: List[Dict[str, Any]] = []
        for _, row in result.iterrows():
            items.append({
                "code": _norm_code(row.get("代码")),
                "name": _s(row.get("名称")),
                "pct_chg": _f(row.get("涨跌幅")),
                "close": _f(row.get("最新价")),
                "limit_price": _f(row.get("涨停价")),
                "amount": _f(row.get("成交额")),
                "turnover": _f(row.get("换手率")),
                "seal_time": _s(row.get("昨日封板时间")),
                "boards": int(_f(row.get("昨日连板数")) or 0),
                "stat": _s(row.get("涨停统计")),
                "industry": _s(row.get("所属行业")),
            })
        items = [x for x in items if x.get("code")]
        if not items:
            return self._fail("昨日涨停池", f"{as_of} 的昨日涨停池为空")

        # 晋级率：今日仍涨停（涨跌幅约等于 9.8%+）视为晋级
        promoted = [x for x in items if (x.get("pct_chg") or 0) >= 9.8]
        payload = {
            "ok": True,
            "as_of": as_of,
            "count": len(items),
            "promoted_count": len(promoted),
            "promote_rate": round(len(promoted) / len(items), 4) if items else 0.0,
            "items": items,
            "summary": self._prev_zt_summary(items, promoted, as_of),
            "notes": ["数据源：东方财富昨日涨停池", "晋级=今日涨幅≥9.8%，仅作近似，不区分是否封板"],
        }
        self._daily_cache[cache_key] = payload
        return payload

    # ------------------------------------------------------------------
    # 个股资金三件套（资金流 / 龙虎榜历史 / 人气趋势）
    # ------------------------------------------------------------------
    def get_stock_capital(self, code: str, detail_limit: int = 1) -> Dict[str, Any]:
        """把「个股主力资金流 + 龙虎榜历史 + 人气排名趋势」合成一次返回。

        三者互相独立：任一项失败不影响其它项，尽量把能拿到的都给出去。
        """
        try:
            from ..core.secid import split_secid  # 延迟导入，复用唯一真源
            info = split_secid(code)
        except Exception:
            return {"ok": False, "code": code, "summary": f"无法识别股票代码 {code}", "money_flow": {}, "lhb": {}, "hot": {}}

        digits = info.get("digits") or code
        market = (info.get("market") or "").upper()
        cache_key = f"stock:{digits}:{detail_limit}"
        now = time.monotonic()
        cached = self._stock_cache.get(cache_key)
        if cached and (now - cached[1]) < _HOT_TTL_SECONDS:
            return cached[0]

        money = self._stock_money_flow(digits)
        lhb = self._stock_lhb(digits, max(1, min(int(detail_limit or 1), 5)))
        hot = self._stock_hot(digits, market)

        ok = any(x.get("ok") for x in (money, lhb, hot))
        payload = {
            "ok": ok,
            "code": digits,
            "as_of": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "money_flow": money,
            "lhb": lhb,
            "hot": hot,
            "summary": self._capital_summary(digits, money, lhb, hot),
            "notes": [
                "资金流=主力净流入（东财，日频）",
                "龙虎榜盘后公布；席位明细取最近一次上榜",
                "人气榜为东财散户关注度排名，非资金流",
            ],
        }
        if ok:
            self._stock_cache[cache_key] = (payload, now)
        return payload

    def _stock_money_flow(self, digits: str) -> Dict[str, Any]:
        """个股主力资金流：复用 stock_service 已有实现，不重复造。"""
        try:
            from .stock_service import stock_service  # 延迟导入避免模块级循环
            raw = stock_service.get_money_flow(digits) or {}
            rows = raw.get("data") or []
            if not rows:
                return {"ok": False, "reason": raw.get("error") or "无资金流记录", "recent": [], "net_sum": None}
            recent = rows[:5]
            # rows 是新->旧（stock_service 已倒序），取最近 5 日净流入之和
            nets = [_f(r.get("main_net_in")) for r in recent]
            total = sum(v for v in nets if v is not None) if any(v is not None for v in nets) else None
            # 连续净流出天数：从最新往前数，遇到非负即止
            neg_streak = _neg_streak(rows)
            return {
                "ok": True,
                "recent": [
                    {"date": r.get("date"), "main_net_in": _f(r.get("main_net_in")),
                     "main_net_pct": _f(r.get("main_net_pct")), "pct_chg": _f(r.get("pct_chg"))}
                    for r in recent
                ],
                "net_sum": total,
                "neg_streak_days": neg_streak,
            }
        except ImportError:
            return {"ok": False, "reason": "akshare 未安装", "recent": [], "net_sum": None}
        except Exception as exc:  # noqa: BLE001
            logger.warning("stock_money_flow_failed code=%s error=%r", digits, exc)
            return {"ok": False, "reason": f"{type(exc).__name__}", "recent": [], "net_sum": None}

    def _stock_lhb(self, digits: str, detail_limit: int) -> Dict[str, Any]:
        """个股龙虎榜：上榜日期列表 + 最近 N 次的买卖席位明细。"""
        try:
            ak = _ak()
            date_df = ak.stock_lhb_stock_detail_date_em(symbol=digits)
        except ImportError:
            return {"ok": False, "reason": "akshare 未安装", "count": 0, "recent_dates": [], "details": []}
        except Exception as exc:  # noqa: BLE001
            logger.warning("stock_lhb_dates_failed code=%s error=%r", digits, exc)
            return {"ok": False, "reason": f"{type(exc).__name__}", "count": 0, "recent_dates": [], "details": []}

        if date_df is None or len(date_df) == 0:
            return {"ok": False, "reason": "该股无龙虎榜记录", "count": 0, "recent_dates": [], "details": []}

        dates = [_s(x) for x in date_df["交易日"].tolist()] if "交易日" in date_df.columns else []
        dates = [d for d in dates if d]
        recent_dates = dates[:5]

        details: List[Dict[str, Any]] = []
        for day in recent_dates[:detail_limit]:
            entry = {"date": day, "reason": "", "buy_seats": [], "sell_seats": []}
            compact = day.replace("-", "")
            for flag, key in (("买入", "buy_seats"), ("卖出", "sell_seats")):
                try:
                    seat_df = ak.stock_lhb_stock_detail_em(symbol=digits, date=compact, flag=flag)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("stock_lhb_seat_failed code=%s date=%s flag=%s error=%r", digits, day, flag, exc)
                    continue
                if seat_df is None or len(seat_df) == 0:
                    continue
                for _, row in seat_df.iterrows():
                    if not entry["reason"]:
                        entry["reason"] = _s(row.get("类型"))
                    entry[key].append({
                        "name": _s(row.get("交易营业部名称")),
                        "buy": _f(row.get("买入金额")),
                        "sell": _f(row.get("卖出金额")),
                        "net": _f(row.get("净额")),
                    })
            details.append(entry)

        return {
            "ok": True,
            "count": len(dates),
            "recent_dates": recent_dates,
            "details": details,
        }

    def _stock_hot(self, digits: str, market: str) -> Dict[str, Any]:
        """个股东财人气排名趋势（最近 30 天）。"""
        symbol = f"{market}{digits}" if market in ("SZ", "SH", "BJ") else digits
        try:
            ak = _ak()
            df = ak.stock_hot_rank_detail_em(symbol=symbol)
        except ImportError:
            return {"ok": False, "reason": "akshare 未安装", "points": []}
        except Exception as exc:  # noqa: BLE001
            logger.warning("stock_hot_failed code=%s error=%r", digits, exc)
            return {"ok": False, "reason": f"{type(exc).__name__}", "points": []}

        if df is None or len(df) == 0:
            return {"ok": False, "reason": "无人气记录", "points": []}

        points: List[Dict[str, Any]] = []
        for _, row in df.tail(30).iterrows():
            points.append({
                "date": _s(row.get("时间")),
                "rank": int(_f(row.get("排名")) or 0),
                "new_fans": _f(row.get("新晋粉丝")),
            })
        latest = points[-1] if points else {}
        first = points[0] if points else {}
        delta = None
        if latest.get("rank") and first.get("rank"):
            delta = first["rank"] - latest["rank"]  # 正数=排名上升（数字变小）
        return {"ok": True, "points": points, "latest_rank": latest.get("rank"), "rank_delta": delta}

    def _capital_summary(self, digits: str, money: Dict[str, Any], lhb: Dict[str, Any], hot: Dict[str, Any]) -> str:
        parts = [f"{digits} 资金动向"]
        if money.get("ok"):
            line = f"近5日主力净流入 {self._yi(money.get('net_sum'))}"
            if (money.get("neg_streak_days") or 0) >= 2:
                line += f"，已连续 {money['neg_streak_days']} 日净流出"
            parts.append(line)
        if lhb.get("ok"):
            latest_date = (lhb.get("recent_dates") or ["-"])[0]
            parts.append(f"历史上榜 {lhb.get('count')} 次，最近 {latest_date}")
        elif lhb.get("reason"):
            parts.append(f"龙虎榜：{lhb.get('reason')}")
        if hot.get("ok"):
            delta = hot.get("rank_delta")
            delta_txt = "" if delta is None else f"（30日{'升' if delta > 0 else '降'}{abs(delta)}名）"
            parts.append(f"人气第 {hot.get('latest_rank')} 名{delta_txt}")
        return "；".join(parts)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _fetch_with_fallback(
        self,
        fetch: Callable[[str], Any],
        date: Optional[str],
        lookback: int = 5,
    ):
        """从指定日（或今天）向前回退，返回第一个非空结果与对应日期。"""
        probe = self._parse_date(date)
        for _ in range(lookback):
            if probe.weekday() >= 5:  # 跳过周末，少打一次请求
                probe -= datetime.timedelta(days=1)
                continue
            day = probe.strftime("%Y-%m-%d")
            try:
                result = fetch(day)
            except ImportError:
                return None, day
            except Exception as exc:  # noqa: BLE001
                logger.warning("lhb_fetch_failed date=%s error=%r", day, exc)
                result = None
            if result is not None and len(result) > 0:
                return result, day
            probe -= datetime.timedelta(days=1)
        return None, probe.strftime("%Y-%m-%d")

    @staticmethod
    def _parse_date(date: Optional[str]) -> datetime.date:
        if date:
            try:
                return datetime.datetime.strptime(date, "%Y-%m-%d").date()
            except ValueError:
                pass
        return datetime.date.today()

    def _normalize_lhb_row(self, row: Any) -> Dict[str, Any]:
        """把东财龙虎榜一行规范成前端/agent 都能用的固定字段。"""
        return {
            "code": _norm_code(row.get("代码")),
            "name": _s(row.get("名称")),
            "date": _s(row.get("上榜日")),
            "close": _f(row.get("收盘价")),
            "pct_chg": _f(row.get("涨跌幅")),
            "net_buy": _f(row.get("龙虎榜净买额")),
            "buy": _f(row.get("龙虎榜买入额")),
            "sell": _f(row.get("龙虎榜卖出额")),
            "amount": _f(row.get("龙虎榜成交额")),
            "turnover": _f(row.get("换手率")),
            "reason": _s(row.get("解读")),
            "list_reason": _s(row.get("上榜原因")),
            "next_1d": _f(row.get("上榜后1日")),
            "next_2d": _f(row.get("上榜后2日")),
            "next_5d": _f(row.get("上榜后5日")),
            "next_10d": _f(row.get("上榜后10日")),
        }

    @staticmethod
    def _yi(value: Optional[float]) -> str:
        if value is None:
            return "-"
        if abs(value) >= 1e8:
            return f"{value / 1e8:.2f}亿"
        if abs(value) >= 1e4:
            return f"{value / 1e4:.0f}万"
        return f"{value:.0f}"

    def _lhb_summary(
        self,
        items: List[Dict[str, Any]],
        top_buy: List[Dict[str, Any]],
        top_sell: List[Dict[str, Any]],
        net_positive: int,
        as_of: str,
    ) -> str:
        parts = [f"龙虎榜 {as_of} 共 {len(items)} 只（净买入 {net_positive} 只 / 净卖出 {len(items) - net_positive} 只）"]
        if top_buy:
            parts.append("净买入：" + "、".join(
                f"{x['name']}（{self._yi(x.get('net_buy'))}）" for x in top_buy[:3]))
        if top_sell:
            parts.append("净卖出：" + "、".join(
                f"{x['name']}（{self._yi(x.get('net_buy'))}）" for x in top_sell[:3]))
        return "；".join(parts)

    def _hot_summary(self, items: List[Dict[str, Any]]) -> str:
        top = [x for x in items[:10] if x.get("name")]
        if not top:
            return "人气榜暂无数据"
        return "人气榜 Top10：" + "、".join(
            f"{x['rank']}.{x['name']}（{(x.get('pct_chg') or 0):+.2f}%）" for x in top)

    def _prev_zt_summary(
        self,
        items: List[Dict[str, Any]],
        promoted: List[Dict[str, Any]],
        as_of: str,
    ) -> str:
        rate = len(promoted) / len(items) if items else 0.0
        boards = {}
        for x in items:
            b = int(x.get("boards") or 0)
            boards[b] = boards.get(b, 0) + 1
        board_text = "、".join(f"{b}板{boards[b]}只" for b in sorted(boards, reverse=True)[:4])
        return (f"昨日涨停 {len(items)} 只，今日晋级 {len(promoted)} 只（晋级率 {rate:.0%}）；"
                f"昨日连板分布：{board_text or '—'}")

    def _fail(self, label: str, reason: str) -> Dict[str, Any]:
        return {
            "ok": False,
            "as_of": None,
            "count": 0,
            "items": [],
            "summary": f"{label}不可用：{reason}",
            "notes": [reason],
        }


lhb_service = LhbService()
