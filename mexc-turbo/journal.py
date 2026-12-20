# -*- coding: utf-8 -*-
"""Nhật ký lệnh: ghi mọi lệnh ĐÃ ĐÓNG vào trades.jsonl để dashboard báo cáo.

Mỗi dòng JSON: thời gian, cặp, hướng, giá vào/ra, SL/TP, PnL (USDT), R,
lý do đóng (TP/SL/manual), chiến lược + regime + điểm tín hiệu, chế độ paper/live.
"""
import json
import os
import threading
import time

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trades.jsonl")
_LOCK = threading.Lock()


def record(symbol, direction, entry, exit_price, sl, tp, pnl, reason,
           by="", regime="", score=0.0, mode="paper", vol=0.0, ts_open=None):
    dist = abs(entry - sl) if sl else 0.0
    if dist > 0:
        r = ((exit_price - entry) / dist) if direction == "long" else ((entry - exit_price) / dist)
    else:
        r = 0.0
    row = {
        "ts_close": time.strftime("%Y-%m-%d %H:%M:%S"),
        "ts_open": ts_open,
        "symbol": symbol, "dir": direction,
        "entry": entry, "exit": exit_price, "sl": sl, "tp": tp,
        "pnl": round(float(pnl), 4), "r": round(float(r), 3),
        "reason": reason, "by": by, "regime": regime,
        "score": round(float(score), 1), "mode": mode, "vol": vol,
    }
    try:
        with _LOCK:
            with open(_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return row


def load():
    rows = []
    try:
        with open(_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except Exception:
                        continue
    except FileNotFoundError:
        pass
    return rows


def stats(rows):
    """Thống kê tổng + theo chiến lược + theo cặp + đường vốn tích lũy (R)."""
    if not rows:
        return {"n": 0, "win": 0, "pf": 0, "net_pnl": 0, "net_r": 0, "avg_r": 0,
                "max_dd_pct": 0, "best_r": 0, "worst_r": 0,
                "by_strategy": {}, "by_symbol": {}, "by_regime": {}, "equity_r": []}
    wins = [r for r in rows if r["pnl"] > 0]
    losses = [r for r in rows if r["pnl"] <= 0]
    pf = (sum(r["pnl"] for r in wins) / abs(sum(r["pnl"] for r in losses))) if losses and sum(r["pnl"] for r in losses) else float("inf")
    # drawdown theo R tích lũy (rủi ro 1%/lệnh quy đổi)
    eq = peak = 100.0
    dd = 0.0
    curve = []
    for r in rows:
        eq *= (1 + r["r"] / 100)
        peak = max(peak, eq)
        dd = max(dd, (peak - eq) / peak * 100)
        curve.append(round(eq, 2))

    def group(key):
        out = {}
        for r in rows:
            k = r.get(key) or "(thủ công)"
            g = out.setdefault(k, {"n": 0, "win": 0, "net_r": 0.0, "net_pnl": 0.0})
            g["n"] += 1
            g["win"] += 1 if r["pnl"] > 0 else 0
            g["net_r"] += r["r"]
            g["net_pnl"] += r["pnl"]
        for g in out.values():
            g["win"] = round(100 * g["win"] / g["n"], 1)
            g["net_r"] = round(g["net_r"], 2)
            g["net_pnl"] = round(g["net_pnl"], 2)
        return dict(sorted(out.items(), key=lambda kv: -kv[1]["net_r"]))

    return {
        "n": len(rows), "win": round(100 * len(wins) / len(rows), 1),
        "pf": (round(pf, 2) if pf != float("inf") else "∞"),
        "net_pnl": round(sum(r["pnl"] for r in rows), 2),
        "net_r": round(sum(r["r"] for r in rows), 2),
        "avg_r": round(sum(r["r"] for r in rows) / len(rows), 3),
        "max_dd_pct": round(dd, 1),
        "best_r": max(r["r"] for r in rows), "worst_r": min(r["r"] for r in rows),
        "by_strategy": group("by"), "by_symbol": group("symbol"),
        "by_regime": group("regime"), "equity_r": curve,
    }
