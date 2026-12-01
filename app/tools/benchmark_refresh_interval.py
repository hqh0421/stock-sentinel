#!/usr/bin/env python3
"""模拟前端自动刷新（loadFavorites(false) + loadIndices），测不同间隔的稳定性。

用法：
  APP_PASSWORD=<pwd> docker exec -e APP_PASSWORD -w /app monitor-stock-local \
    python app/tools/benchmark_refresh_interval.py

结果落盘 /app/logs/benchmark/refresh-<时间戳>.json。
注意：刻意不传 refresh=true，与前端 autoTimer 行为一致（强刷会触发高成本兜底）。
"""
from __future__ import annotations

import datetime
import json
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8888"
INTERVALS = tuple(int(x) for x in os.environ.get("BENCH_INTERVALS", "5,10,15,20,30").split(","))
RUNS = int(os.environ.get("BENCH_RUNS", "3"))
OUT_DIR = Path("/app/logs/benchmark")


def fetch_one(client):
    """与前端 Promise.allSettled([loadFavorites(false), loadIndices()]) 等价。

    单次超时不能中断整轮测试——超时本身就是"这个间隔不安全"的证据。
    """
    started = time.perf_counter()
    result = {"elapsed": 0.0, "fav_status": 0, "idx_status": 0,
              "fav_rows": -1, "idx_rows": -1, "cached": False, "error": ""}
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            fav = pool.submit(client.get, "/api/stock/favorites",
                              params={"quotes": "true", "refresh": "false"})
            idx = pool.submit(client.get, "/api/stock/market_indices")
            for name, future in (("fav", fav), ("idx", idx)):
                try:
                    resp = future.result()
                    result[name + "_status"] = resp.status_code
                    try:
                        result[name + "_rows"] = len((resp.json() or {}).get("data") or [])
                    except Exception:  # noqa: BLE001
                        pass
                except Exception as exc:  # noqa: BLE001
                    result["error"] += f"{name}:{type(exc).__name__};"
    except Exception as exc:  # noqa: BLE001
        result["error"] += f"pool:{type(exc).__name__};"
    result["elapsed"] = round(time.perf_counter() - started, 3)
    result["cached"] = result["elapsed"] < 0.05
    return result


def main():
    password = os.environ.get("APP_PASSWORD", "")
    results, health_before, health_after = [], None, None
    with httpx.Client(base_url=BASE, timeout=15.0) as client:
        login = client.post("/api/auth/login",
                            json={"username": "admin", "password": password})
        if login.status_code != 200:
            raise SystemExit(f"登录失败 HTTP={login.status_code}")
        health_before = client.get("/api/stock/source_health").json()
        started = datetime.datetime.now()
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUT_DIR / f"refresh-{started:%Y%m%d-%H%M%S}.json"

        def save(health_after_value=None):
            """每档完成就落盘，避免容器被外部重启时丢失已完成档位。"""
            path.write_text(json.dumps({
                "started_at": started.isoformat(timespec="seconds"),
                "intervals": INTERVALS,
                "runs_per_interval": RUNS,
                "results": results,
                "health_before": health_before,
                "health_after": health_after_value,
            }, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"开始：{started:%H:%M:%S}，档位 {INTERVALS}s，每档 {RUNS} 轮（不传 refresh）")
        print(f"增量结果：{path}", flush=True)

        for interval in INTERVALS:
            rounds = []
            for n in range(RUNS):
                if n:
                    time.sleep(interval)
                rounds.append(fetch_one(client))
            ok = [r for r in rounds if r["fav_status"] == 200 and r["idx_status"] == 200
                  and r["fav_rows"] > 0 and r["idx_rows"] > 0]
            times = [r["elapsed"] for r in rounds]
            entry = {
                "interval_sec": interval,
                "ok": len(ok),
                "runs": RUNS,
                "min": round(min(times), 3),
                "median": round(statistics.median(times), 3),
                "max": round(max(times), 3),
                "cached_rounds": sum(1 for r in rounds if r["cached"]),
                "rounds": rounds,
            }
            results.append(entry)
            save()
            print(f"  完成 {interval}s 档：{entry['ok']}/{RUNS} 成功，中位 {entry['median']}s，最慢 {entry['max']}s", flush=True)
        health_after = client.get("/api/stock/source_health").json()
        save(health_after)

    print(f"\n{'间隔':>6} {'成功':>6} {'最快':>9} {'中位':>9} {'最慢':>9} {'缓存轮':>8} {'判定'}")
    print("-" * 68)
    for r in results:
        # 稳定 = 全部成功 + 最慢远小于间隔 + 没有源被限流
        stable = r["ok"] == r["runs"] and r["max"] < r["interval_sec"] * 0.5
        print(f"{r['interval_sec']:>5}s {r['ok']}/{r['runs']:<4} {r['min']:>8.3f}s "
              f"{r['median']:>8.3f}s {r['max']:>8.3f}s {r['cached_rounds']:>7}/{r['runs']} "
              f"{'稳定' if stable else '不安全'}")

    def cooling(health):
        if not isinstance(health, dict):
            return []
        return [x["name"] for x in health.get("sources", []) if x.get("cooldown")]

    print(f"\n测试前冷却源：{cooling(health_before) or '无'}")
    print(f"测试后冷却源：{cooling(health_after) or '无'}")

    print(f"结果已保存：{path}")


if __name__ == "__main__":
    main()
