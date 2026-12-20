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
           by="", regime="", score=0.0, mode="paper", vol=0.0, ts_open=None,
           families="", fam_scores=None, atr_pct=None, funding_rate=None, ts_open_epoch=None):
    dist = abs(entry - sl) if sl else 0.0
    if dist > 0:
        r = ((exit_price - entry) / dist) if direction == "long" else ((entry - exit_price) / dist)
    else:
        r = 0.0
    hour_utc = None
    if ts_open_epoch:
        try:
            hour_utc = time.gmtime(float(ts_open_epoch)).tm_hour
        except Exception:
            hour_utc = None
    row = {
        "ts_close": time.strftime("%Y-%m-%d %H:%M:%S"),
        "ts_open": ts_open,
        "symbol": symbol, "dir": direction,
        "entry": entry, "exit": exit_price, "sl": sl, "tp": tp,
        "pnl": round(float(pnl), 4), "r": round(float(r), 3),
        "reason": reason, "by": by, "regime": regime,
        "score": round(float(score), 1), "mode": mode, "vol": vol,
        "families": families or "", "fam_scores": fam_scores or {},
        "hour_utc": hour_utc,
        "atr_pct": (round(float(atr_pct), 4) if atr_pct is not None else None),
        "funding_rate": (round(float(funding_rate), 6) if funding_rate is not None else None),
    }
    try:
        with _LOCK:
            with open(_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            _backup_if_needed()
    except Exception:
        pass
    return row


_BACKUP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backup")
_last_backup_day = None


def _backup_if_needed():
    """
    Nhật ký giao dịch là dữ liệu QUAN TRỌNG — lưu vĩnh viễn, không bao giờ tự xóa.
    Mỗi ngày sao lưu 1 bản vào backup/trades-YYYY-MM-DD.jsonl (giữ tất cả các bản).
    """
    global _last_backup_day
    today = time.strftime("%Y-%m-%d")
    if _last_backup_day == today or not os.path.exists(_PATH):
        return
    try:
        os.makedirs(_BACKUP_DIR, exist_ok=True)
        dst = os.path.join(_BACKUP_DIR, f"trades-{today}.jsonl")
        if not os.path.exists(dst):
            with open(_PATH, "rb") as src, open(dst, "wb") as out:
                out.write(src.read())
        _last_backup_day = today
    except Exception:
        pass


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
                "by_strategy": {}, "by_symbol": {}, "by_regime": {}, "equity_r": [],
                "by_hour": {}, "by_session": {}, "by_family": {}, "by_score_band": {}}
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

    def group_pf(pairs):
        """pairs: list (key, row) — một lệnh có thể thuộc nhiều nhóm (họ)."""
        out = {}
        for k, r in pairs:
            g = out.setdefault(k, {"n": 0, "win": 0, "net_r": 0.0, "net_pnl": 0.0, "_gp": 0.0, "_gl": 0.0})
            g["n"] += 1
            g["win"] += 1 if r["pnl"] > 0 else 0
            g["net_r"] += r["r"]
            g["net_pnl"] += r["pnl"]
            if r["r"] > 0:
                g["_gp"] += r["r"]
            else:
                g["_gl"] += -r["r"]
        for g in out.values():
            g["win"] = round(100 * g["win"] / g["n"], 1)
            g["net_r"] = round(g["net_r"], 2)
            g["net_pnl"] = round(g["net_pnl"], 2)
            g["pf"] = round(g["_gp"] / g["_gl"], 2) if g["_gl"] > 0 else ("∞" if g["_gp"] > 0 else 0)
            del g["_gp"], g["_gl"]
        return dict(sorted(out.items(), key=lambda kv: str(kv[0])))

    def _hour_of(r):
        h = r.get("hour_utc")
        if h is None and r.get("ts_open"):
            try:  # ts_open là giờ máy (VN, UTC+7) -> đổi về UTC
                h = (int(str(r["ts_open"])[11:13]) - 7) % 24
            except Exception:
                h = None
        return h

    def _session(h):
        if h is None:
            return "(không rõ giờ)"
        if 0 <= h < 7:
            return "Á 00–07 UTC"
        if 7 <= h < 13:
            return "Âu 07–13 UTC"
        if 13 <= h < 21:
            return "Mỹ 13–21 UTC"
        return "Đêm 21–24 UTC"

    def _band(r):
        s = float(r.get("score") or 0)
        return "≥70" if s >= 70 else ("65–69.9" if s >= 65 else ("60–64.9" if s >= 60 else "<60/thủ công"))

    by_hour = group_pf([(f"{_hour_of(r):02d}h" if _hour_of(r) is not None else "(?)", r) for r in rows])
    by_session = group_pf([(_session(_hour_of(r)), r) for r in rows])
    fam_pairs = []
    for r in rows:
        fams = list((r.get("fam_scores") or {}).keys()) or [x for x in str(r.get("families", "")).split("+") if x]
        for f in fams:
            fam_pairs.append((f, r))
    by_family = group_pf(fam_pairs)
    by_score_band = group_pf([(_band(r), r) for r in rows])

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
        "by_hour": by_hour, "by_session": by_session,
        "by_family": by_family, "by_score_band": by_score_band,
    }
