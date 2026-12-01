#!/usr/bin/env python3
"""行情数据源耗时基准：在容器内跑，逐项记录拿到数据的时间。

用法（宿主机 Git Bash）：
  MSYS_NO_PATHCONV=1 docker exec -w /app monitor-stock-local python app/tools/benchmark_data_sources.py
  MSYS_NO_PATHCONV=1 docker exec -w /app monitor-stock-local python app/tools/benchmark_data_sources.py --compare /app/logs/benchmark/bench-xxx.json

容器只挂载了 app/config/logs/frontend，所以脚本放在 app/tools/，
结果落盘 /app/logs/benchmark/<时间戳>.json（宿主机 logs/benchmark/ 可见）。
换网络后重跑同一脚本，用 --compare 指向旧结果即可逐项看快了还是慢了。
"""
from __future__ import annotations

import argparse
import datetime
import json
import statistics
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, "/app")

from app.services.sources import amazingdata_source as ad  # noqa: E402
from app.services.stock_service import stock_service as s  # noqa: E402

TARGETS = s._INDEX_TARGETS
CODE = "601318.SH"
END = datetime.datetime.now().strftime("%Y-%m-%d")
START = (datetime.datetime.now() - datetime.timedelta(days=40)).strftime("%Y-%m-%d")
OUT_DIR = Path("/app/logs/benchmark")


def as_rows(value):
    return f"{len(value)}行" if isinstance(value, (list, dict)) else str(value)[:40]


def as_api_rows(value):
    return f"{len((value or {}).get('data') or [])}行"


def as_price(value):
    price = (value or {}).get("price")
    return f"价={price}" if price else "无价"


def timed(name, fn, runs=2, extract=as_rows):
    samples, seen, last_err = [], [], ""
    for _ in range(runs):
        started = time.perf_counter()
        try:
            value = fn()
            samples.append(time.perf_counter() - started)
            seen.append(extract(value))
        except Exception as exc:  # noqa: BLE001
            samples.append(time.perf_counter() - started)
            last_err = f"{type(exc).__name__}: {str(exc)[:100]}"
    case = {
        "name": name,
        "ok": sum(1 for v in seen if v and v != "0行" and "无价" not in v),
        "runs": runs,
        "min": round(min(samples), 3),
        "median": round(statistics.median(samples), 3),
        "max": round(max(samples), 3),
        "data": seen[-1] if seen else "-",
    }
    if last_err:
        case["error"] = last_err
    return case


def sina_hq():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        "https://hq.sinajs.cn/list=sh000001",
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"},
    )
    return opener.open(req, timeout=3).read().decode("gbk", "ignore")


def build_cases():
    cases = []
    cases.append(timed("指数·腾讯批量(主源)", lambda: s._tencent_tool.fetch_quotes(
        [symbol for symbol, _ in TARGETS])))
    cases.append(timed("指数·东财批量(回退1)", lambda: s._fetch_indices_backup(TARGETS)))
    cases.append(timed("指数·腾讯ifzq(回退2)", lambda: s._fetch_indices_ifzq(TARGETS)))

    key = s._source_cache_key("market_indices")
    s._source_cache.pop(key, None)
    cases.append(timed("指数API·冷缓存", s.get_market_indices, runs=1, extract=as_api_rows))
    cases.append(timed("指数API·热缓存", s.get_market_indices, runs=1, extract=as_api_rows))
    cases.append(timed("个股快照·腾讯批量", lambda: s._tencent_tool.fetch_quotes([CODE, "600519.SH"])))
    cases.append(timed("分时·腾讯ifzq", lambda: s._tencent_tool.fetch_minute(CODE, days=1)))
    cases.append(timed("快照·雪球", lambda: s._xueqiu_tool.fetch_quote_by_code(CODE), extract=as_price))
    cases.append(timed("日K·雪球", lambda: s._xueqiu_tool.fetch_kline_by_code(
        CODE, start_date=START, end_date=END, count=60)))
    cases.append(timed("日K·东财", lambda: s._fetch_eastmoney_kline(CODE, START, END)))
    cases.append(timed("日K·baostock", lambda: s._fetch_baostock_kline(CODE, START, END)))

    cases.append({
        "name": "星耀·池就绪", "ok": 1, "runs": 1,
        "min": 0, "median": 0, "max": 0,
        "data": f"ready={ad.pool_ready()}",
    })
    tool = s._get_amazingdata_tool()
    if tool is not None:
        cases.append(timed("星耀·快照(8s上限)", lambda: tool.fetch_spot_quotes(
            [CODE], timeout_sec=8.0), runs=1))
        cases.append(timed("星耀·日K(22s上限)", lambda: tool.fetch_kline(
            [CODE], START, END, "d"), runs=1))
    else:
        cases.append({"name": "星耀·快照", "ok": 0, "runs": 0, "data": "无凭证"})
    cases.append(timed("新浪hq·DNS连通", sina_hq, runs=1,
                       extract=lambda v: f"{len(v)}字符"))
    return cases


def render(cases, baseline=None):
    base = {c["name"]: c for c in (baseline or [])} if baseline else {}
    print(f"\n{'接口':<22} {'成功':>5} {'最快':>8} {'中位':>8} {'最慢':>8}  {'数据':<14} {'对比基准'}")
    print("-" * 90)
    for c in cases:
        delta = ""
        if c["name"] in base and c["ok"]:
            old = base[c["name"]].get("median")
            if isinstance(old, (int, float)):
                delta = f"{c['median'] - old:+.3f}s (基准 {old}s)"
        print(f"{c['name']:<22} {c['ok']}/{c['runs']:<3} {c['min']:>7.3f}s {c['median']:>7.3f}s "
              f"{c['max']:>7.3f}s  {c['data']:<14} {delta}")
        if c.get("error"):
            print(f"    └ {c['error']}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compare", help="旧结果 json 路径，用于对比")
    args = parser.parse_args()

    baseline = None
    if args.compare:
        with open(args.compare, encoding="utf-8") as f:
            baseline = json.load(f).get("cases")

    started = datetime.datetime.now()
    print(f"开始：{started:%Y-%m-%d %H:%M:%S}（容器内网络）")
    cases = build_cases()
    render(cases, baseline)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"bench-{started:%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({
        "started_at": started.isoformat(timespec="seconds"),
        "cases": cases,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果已保存：{path}")


if __name__ == "__main__":
    main()
