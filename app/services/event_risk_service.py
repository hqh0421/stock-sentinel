"""事件风险摘要：解禁队列 + 业绩预告。

纪律
----
- akshare 延迟导入，未安装/取数失败返回 ``ok=False``，不抛异常；
- 只做结构化摘要，不解析公告正文，不给买卖建议；
- 按代码 + 日期缓存，避免同一轮对话反复请求外部接口。
"""
from __future__ import annotations

import datetime
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger("app.event_risk")


def _ak():
    import akshare as ak  # noqa: PLC0415
    return ak


def _s(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() == "nan" else text


def _f(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        fv = float(value)
    except (TypeError, ValueError):
        return None
    return fv if fv == fv else None


def _norm_code(value: Any) -> str:
    text = _s(value).upper()
    for prefix in ("SH", "SZ", "BJ"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if "." in text:
        text = text.split(".", 1)[0]
    return text.zfill(6) if text.isdigit() else text


def _pick(row: Dict[str, Any], aliases: List[str]) -> Any:
    mapping = {_s(k): v for k, v in row.items()}
    for alias in aliases:
        if alias in mapping and mapping[alias] not in (None, ""):
            return mapping[alias]
    return None


def _parse_date(value: Any) -> Optional[datetime.date]:
    text = _s(value)
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.datetime.strptime(text[:10] if fmt != "%Y%m%d" else text[:8], fmt).date()
        except ValueError:
            continue
    return None


def _recent_quarters(today: datetime.date, count: int = 8) -> List[datetime.date]:
    out: List[datetime.date] = []
    for offset in range(count):
        year = today.year - offset // 4
        month = 3 + (offset % 4) * 3
        last_day = 31 if month in (3, 12) else 30
        end = datetime.date(year, month, last_day)
        if end <= today:
            out.append(end)
    return out


def _fail(reason: str) -> Dict[str, Any]:
    return {"ok": False, "reason": reason, "summary": reason}


class EventRiskService:
    def __init__(self) -> None:
        self._cache: Dict[str, Dict[str, Any]] = {}

    def get_event_risk(self, code: str, force: bool = False) -> Dict[str, Any]:
        digits = _norm_code(code)
        if not digits or not digits.isdigit():
            return _fail("无法识别证券代码")
        today = datetime.date.today()
        cache_key = f"{digits}:{today.isoformat()}"
        if not force and cache_key in self._cache:
            return self._cache[cache_key]

        failures: List[str] = []
        release, release_error = self._fetch_release(digits, today)
        if release_error:
            failures.append(f"解禁队列：{release_error}")
        forecast, forecast_error = self._fetch_forecast(digits, today)
        if forecast_error:
            failures.append(f"业绩预告：{forecast_error}")

        if release is None and forecast is None:
            result = _fail("；".join(failures) or "事件数据不可用")
            self._cache[cache_key] = result
            return result

        release_rows = release or []
        forecast_rows = forecast or []
        lines = [f"{digits} 事件风险摘要（{today.isoformat()}）："]
        if release_rows:
            lines.append(f"- 未来 30 天查到 {len(release_rows)} 条解禁记录：")
            for row in release_rows[:5]:
                lines.append(
                    f"  - {row.get('date') or '日期未知'}｜{row.get('type') or '类型未知'}"
                    f"｜比例 {row.get('ratio_pct') if row.get('ratio_pct') is not None else '未知'}"
                )
        else:
            lines.append("- 未查到未来 30 天解禁记录（不等于无风险）")
        if forecast_rows:
            lines.append(f"- 最近业绩预告 {len(forecast_rows)} 条：")
            for row in forecast_rows[:3]:
                lines.append(
                    f"  - {row.get('report_date') or '报告期未知'}｜"
                    f"{row.get('type') or '类型未知'}｜幅度 {row.get('change_pct') if row.get('change_pct') is not None else '未知'}"
                )
        else:
            lines.append("- 最近 8 个季度未查到业绩预告")
        if failures:
            lines.append("- 不可用项：" + "；".join(failures))

        result = {
            "ok": True,
            "code": digits,
            "as_of": today.isoformat(),
            "release": release_rows,
            "forecast": forecast_rows,
            "unavailable": failures,
            "summary": "\n".join(lines),
            "notes": ["仅陈述已查到的事件事实，不构成买卖建议"],
        }
        self._cache[cache_key] = result
        return result

    def _fetch_release(self, digits: str, today: datetime.date) -> tuple[Optional[List[Dict[str, Any]]], str]:
        try:
            df = _ak().stock_restricted_release_queue_em(symbol=digits)
        except ImportError:
            return None, "akshare 未安装"
        except Exception as exc:  # noqa: BLE001
            return None, str(exc)[:120]
        rows: List[Dict[str, Any]] = []
        try:
            records = df.to_dict("records") if df is not None else []
        except Exception as exc:  # noqa: BLE001
            return None, f"返回结构异常：{exc}"[:120]
        for row in records:
            if not isinstance(row, dict):
                continue
            if _norm_code(_pick(row, ["股票代码", "代码", "证券代码"])) != digits:
                continue
            release_date = _parse_date(_pick(row, ["解禁时间", "解禁日期", "日期", "上市流通日期"]))
            if release_date is None:
                continue
            days = (release_date - today).days
            if days < 0 or days > 30:
                continue
            ratio = _f(_pick(row, ["占总股本比例", "解禁比例", "占比", "比例"]))
            rows.append({
                "date": release_date.isoformat(),
                "type": _s(_pick(row, ["限售股类型", "股份类型", "类型"])),
                "shares": _f(_pick(row, ["解禁数量", "解禁股数"])),
                "ratio_pct": round(ratio, 4) if ratio is not None else None,
            })
        rows.sort(key=lambda r: r["date"])
        return rows, ""

    def _fetch_forecast(self, digits: str, today: datetime.date) -> tuple[Optional[List[Dict[str, Any]]], str]:
        errors: List[str] = []
        for quarter in _recent_quarters(today):
            try:
                df = _ak().stock_yjyg_em(date=quarter.strftime("%Y%m%d"))
            except ImportError:
                return None, "akshare 未安装"
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc)[:80])
                continue
            try:
                records = df.to_dict("records") if df is not None else []
            except Exception as exc:  # noqa: BLE001
                errors.append(f"返回结构异常：{exc}"[:80])
                continue
            rows: List[Dict[str, Any]] = []
            for row in records:
                if not isinstance(row, dict):
                    continue
                if _norm_code(_pick(row, ["股票代码", "代码", "证券代码"])) != digits:
                    continue
                rows.append({
                    "report_date": quarter.isoformat(),
                    "type": _s(_pick(row, ["业绩预告类型", "预告类型", "预测内容", "类型"])),
                    "change_pct": _f(_pick(row, ["变动幅度", "预测数值", "幅度"])),
                    "announce_date": _s(_pick(row, ["公告日期", "更新日期"])),
                })
            if rows:
                return rows[:5], ""
        if errors:
            return [], errors[0]
        return [], ""


event_risk_service = EventRiskService()
