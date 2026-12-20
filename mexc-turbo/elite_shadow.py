# -*- coding: utf-8 -*-
"""
Tay bóng Min60 elite-12 (v5.1) — chạy song song hệ M1/M3/M5 để so PF trên cùng
dữ liệu thị trường thật.

Lý do: bằng chứng dài hạn mạnh nhất hiện có thuộc hệ Min60 elite-12
(PF 1,25 / 180 ngày Min60 thật, test 1,41), trong khi hệ khung nhỏ mới có
31 ngày M1 và bản M5-proxy 180 ngày cho PF 0,82–0,85. Tay bóng này ghi lệnh ảo
theo đúng luật elite (đồng thuận họ trên Min60) để sau 4–8 tuần paper có số
liệu đối chứng trực tiếp: hệ nào thắng trên cùng giai đoạn thì hệ đó được xét
tiền thật.

Luật (khớp backtest v3): đánh giá 12 chiến lược elite trên nến Min60 vừa đóng;
đồng thuận theo họ (mỗi họ lấy điểm cao nhất); vào lệnh khi ≥2 họ cùng hướng
hoặc 1 họ điểm ≥82; SL/TP neo ATR Min60 theo hệ số của họ mạnh nhất; khớp ở
open nến M1 kế tiếp; thoát xét trên M1 (SL trước TP), giữ tối đa 3 ngày;
phí taker + trượt 0,03%/chiều. Mỗi cặp tối đa 1 vị thế ảo, cooldown 4 giờ.
Chỉ ghi `elite_shadow.jsonl`, không bao giờ vào lệnh thật.
"""
import json
import os
import threading
import time

import mtf

ELITE = ["vol_contraction_expansion", "squeeze_15", "ema_12_26", "golden_cross",
         "ichimoku_cloud", "adx_di_cross", "macd_zero", "squeeze_25", "bos_swing",
         "news_fade", "tema_cross", "bb_breakout"]
COST_SIDE = 0.0003
MAX_HOLD_MIN = 4320
COOLDOWN_MIN = 240
MIN_AGREE_FAMS = 2
SINGLE_STRONG = 82.0


def _pf(rs):
    pos = sum(r for r in rs if r > 0)
    neg = sum(r for r in rs if r <= 0)
    if neg == 0:
        return float("inf") if pos > 0 else 0.0
    return pos / abs(neg)


def _stats(rs):
    if not rs:
        return {"n": 0, "win": 0.0, "pf": 0.0, "net_r": 0.0, "avg_r": 0.0}
    pf = _pf(rs)
    return {"n": len(rs),
            "win": round(100 * sum(1 for r in rs if r > 0) / len(rs), 1),
            "pf": (round(pf, 2) if pf != float("inf") else "∞"),
            "net_r": round(sum(rs), 2),
            "avg_r": round(sum(rs) / len(rs), 3)}


class EliteShadow:
    def __init__(self, cfg=None, base_dir=None):
        self.cfg = cfg
        base = base_dir or os.path.dirname(os.path.abspath(__file__))
        self.path = os.path.join(base, "elite_shadow.jsonl")
        self.open_path = os.path.join(base, "elite_shadow_open.json")
        self.enabled = True
        if cfg is not None:
            self.enabled = bool(getattr(cfg, "elite_shadow_enabled", True))
        self._lock = threading.Lock()
        self._open = {}
        self._pending = {}
        self._cooldown = {}
        self._last_ts = {}
        self._last_eval_hour = {}
        self._load()

    # ------------------------------------------------------------ lưu trữ
    def _load(self):
        try:
            with open(self.open_path, encoding="utf-8") as f:
                d = json.load(f)
            self._open = d.get("open", {})
            self._pending = d.get("pending", {})
            self._cooldown = {k: int(v) for k, v in d.get("cooldown", {}).items()}
            self._last_ts = {k: int(v) for k, v in d.get("last_ts", {}).items()}
            self._last_eval_hour = {k: int(v) for k, v in d.get("last_eval_hour", {}).items()}
        except Exception:
            pass

    def _save(self):
        try:
            tmp = self.open_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"open": self._open, "pending": self._pending,
                           "cooldown": self._cooldown, "last_ts": self._last_ts,
                           "last_eval_hour": self._last_eval_hour}, f, ensure_ascii=False)
            os.replace(tmp, self.open_path)
        except Exception:
            pass

    def load_closed(self):
        rows = []
        try:
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        rows.append(json.loads(line))
        except Exception:
            pass
        return rows

    # ------------------------------------------------------------ đánh giá Min60
    def evaluate(self, symbol, m60_ctx, now_ts):
        """Đánh giá elite trên nến Min60 vừa đóng. Gọi khi qua mốc giờ mới."""
        if not self.enabled or not m60_ctx:
            return None
        hour = int(now_ts) // 3600
        with self._lock:
            if self._last_eval_hour.get(symbol) == hour:
                return None
            self._last_eval_hour[symbol] = hour
            times = m60_ctx.get("times") or []
            j = -1
            for idx in range(len(times) - 1, -1, -1):
                if times[idx] + 3600 <= now_ts:
                    j = idx
                    break
            if j < 210 or symbol in self._open or symbol in self._pending:
                self._save()
                return None
            if now_ts < self._cooldown.get(symbol, 0):
                self._save()
                return None
            fired, regime = mtf.evaluate_tf(m60_ctx, j, ELITE)
            # fired: (name, family, dir, sl_m, tp_m, score) — đồng thuận họ
            best_dir = {}
            for (name, fam, d, sl_m, tp_m, score) in fired:
                f = {"name": name, "family": fam, "direction": d,
                     "sl_mult": sl_m, "tp_mult": tp_m, "score": float(score)}
                cur = best_dir.setdefault(d, {})
                if fam not in cur or f["score"] > cur[fam]["score"]:
                    cur[fam] = f
            chosen = None
            for d, fams in best_dir.items():
                top = max(fams.values(), key=lambda x: x["score"])
                if len(fams) >= MIN_AGREE_FAMS or top["score"] >= SINGLE_STRONG:
                    cand = (d, fams, top)
                    if chosen is None or top["score"] > chosen[2]["score"]:
                        chosen = cand
            if not chosen:
                self._save()
                return None
            d, fams, top = chosen
            atr = m60_ctx["ind"]["atr"][j]
            if not atr or atr <= 0:
                self._save()
                return None
            self._pending[symbol] = {
                "id": f"{symbol}-elite-{int(times[j])}",
                "symbol": symbol, "dir": d, "ts_signal": int(now_ts),
                "atr_m60": float(atr),
                "sl_mult": float(top.get("sl_mult", 1.5)),
                "tp_mult": float(top.get("tp_mult", 2.4)),
                "families": sorted(fams.keys()),
                "names": sorted({f["name"] for f in fams.values()}),
                "score": round(float(top["score"]), 1),
                "regime": (regime or {}).get("name", ""),
            }
            self._save()
            return self._pending[symbol]

    # ------------------------------------------------------------ nạp nến M1
    def on_candle(self, symbol, ts, o, h, l, c):
        if not self.enabled:
            return []
        ts = int(ts)
        closed = []
        with self._lock:
            if ts <= self._last_ts.get(symbol, -1):
                return []
            self._last_ts[symbol] = ts
            pen = self._pending.get(symbol)
            if pen is not None and ts > pen["ts_signal"]:
                del self._pending[symbol]
                entry = float(o)
                atr = pen["atr_m60"]
                d = pen["dir"]
                sl = entry - pen["sl_mult"] * atr if d == "long" else entry + pen["sl_mult"] * atr
                tp = entry + pen["tp_mult"] * atr if d == "long" else entry - pen["tp_mult"] * atr
                pen.update({"entry": entry, "sl": sl, "tp": tp,
                            "dist": abs(entry - sl), "ts_open": ts})
                self._open[symbol] = pen
            pos = self._open.get(symbol)
            if pos is not None:
                d = pos["dir"]
                xp, reason = None, None
                if d == "long":
                    if l <= pos["sl"]:
                        xp, reason = pos["sl"], "SL"
                    elif h >= pos["tp"]:
                        xp, reason = pos["tp"], "TP"
                else:
                    if h >= pos["sl"]:
                        xp, reason = pos["sl"], "SL"
                    elif l <= pos["tp"]:
                        xp, reason = pos["tp"], "TP"
                if xp is None and ts - pos["ts_open"] >= MAX_HOLD_MIN * 60:
                    xp, reason = float(c), "TIME"
                if xp is not None:
                    del self._open[symbol]
                    dist = pos["dist"]
                    gross = ((xp - pos["entry"]) / dist) if d == "long" else ((pos["entry"] - xp) / dist)
                    cost = (pos["entry"] * COST_SIDE + xp * COST_SIDE) / dist
                    row = dict(pos)
                    row.update({"exit": float(xp), "reason": reason, "ts_close": ts,
                                "hold_min": (ts - pos["ts_open"]) // 60,
                                "r": round(gross - cost, 4)})
                    try:
                        with open(self.path, "a", encoding="utf-8") as f:
                            f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    except Exception:
                        pass
                    closed.append(row)
                    self._cooldown[symbol] = ts + COOLDOWN_MIN * 60
            self._save()
        return closed

    # ------------------------------------------------------------ thống kê
    def stats(self):
        rows = sorted(self.load_closed(), key=lambda r: r.get("ts_close", 0))
        by_symbol = {}
        for r in rows:
            by_symbol.setdefault(r.get("symbol", "?"), []).append(float(r["r"]))
        return {"all": _stats([float(r["r"]) for r in rows]),
                "by_symbol": {k: _stats(v) for k, v in sorted(by_symbol.items())},
                "open": [dict(p) for p in self._open.values()]}
