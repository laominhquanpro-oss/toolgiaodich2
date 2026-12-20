# -*- coding: utf-8 -*-
"""
Tay NGƯỢC XU HƯỚNG strict 3/3 — SHADOW ONLY (v5).

Bằng chứng nền (backtest 20/12/2026): bản 2/3 điều kiện PF 0.66 (bị loại),
bản strict 3/3 PF 3.13 nhưng chỉ 19 lệnh — chưa đủ tin. Lớp này chỉ ghi
lệnh ảo vào counter_shadow.jsonl để tích lũy mẫu 6–10 tuần; KHÔNG bao giờ
vào lệnh thật, KHÔNG cộng điểm vào hệ thuận xu hướng.

Định nghĩa chốt:
  • Cực đoan 3/3 trên M5 (xét 3 nến M5 gần nhất): |z-score 20| ≥ 2.2 VÀ
    RSI ≤18 (long) / ≥82 (short) VÀ chạm Bollinger 2.5σ.
  • Trigger (≥1): sweep M5 (quét cực trị 20 nến rồi đóng lại trong range),
    phân kỳ RSI M3, hoặc engulfing M3. (Engulfing M1 đã bị loại: PF 0.63.)
  • Cổng M60: chặn khi ADX(M60) ≥30 và xu hướng M60 chống lệnh.
  • TP = EMA21 M5; SL = ngoài cực trị 15 phút + 0.3×ATR(M5); hết hạn 120′;
    tối đa 1 vị thế ảo/cặp; cooldown 30′. Chỉ ghi khi RR ≥ 1.0.
  • Chi phí như lệnh thật: phí taker 0.02% + trượt 0.01% mỗi chiều, SL trước TP.
"""
import json
import os
import statistics
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
FEE_SLIP_SIDE = 0.0003
MAX_HOLD_MIN = 120
COOLDOWN_MIN = 30


def _sma_std(vals, n=20):
    w = vals[-n:]
    if len(w) < n:
        return None, None
    return statistics.fmean(w), statistics.pstdev(w)


def _extreme_3of3(m5, direction):
    """3/3 cực đoan trên M5 trong 3 nến gần nhất."""
    c, ind = m5["c"], m5["ind"]
    if len(c) < 25:
        return False
    rsi = ind.get("rsi") or []
    for back in (1, 2, 3):
        i = len(c) - back
        if i < 20 or i >= len(rsi) or rsi[i] is None:
            continue
        mu, sd = _sma_std(c[: i + 1])
        if not sd:
            continue
        z = (c[i] - mu) / sd
        lo = m5["l"][i] if i < len(m5["l"]) else c[i]
        hi = m5["h"][i] if i < len(m5["h"]) else c[i]
        if direction == "long":
            if z <= -2.2 and rsi[i] <= 18 and lo <= mu - 2.5 * sd:
                return True
        else:
            if z >= 2.2 and rsi[i] >= 82 and hi >= mu + 2.5 * sd:
                return True
    return False


def _sweep_m5(m5, direction):
    h, l, c = m5["h"], m5["l"], m5["c"]
    if len(c) < 22:
        return False
    if direction == "long":
        prior_low = min(l[-21:-1])
        return l[-1] < prior_low and c[-1] > prior_low
    prior_high = max(h[-21:-1])
    return h[-1] > prior_high and c[-1] < prior_high


def _engulfing_m3(m3, direction):
    if not m3 or len(m3["c"]) < 3:
        return False
    o, c = m3["o"], m3["c"]
    if direction == "long":
        return c[-2] < o[-2] and c[-1] > o[-1] and c[-1] >= o[-2] and o[-1] <= c[-2]
    return c[-2] > o[-2] and c[-1] < o[-1] and c[-1] <= o[-2] and o[-1] >= c[-2]


def _rsi_divergence_m3(m3, direction):
    if not m3:
        return False
    c, rsi = m3["c"], (m3["ind"].get("rsi") or [])
    n = min(len(c), len(rsi))
    if n < 12:
        return False
    w = 10
    seg_c, seg_r = c[-w:], rsi[-w:]
    if any(x is None for x in seg_r):
        return False
    half = w // 2
    if direction == "long":
        return min(seg_c[half:]) < min(seg_c[:half]) and min(seg_r[half:]) > min(seg_r[:half])
    return max(seg_c[half:]) > max(seg_c[:half]) and max(seg_r[half:]) < max(seg_r[:half])


class CounterShadow:
    def __init__(self, base_dir=None, cfg=None):
        self.base_dir = base_dir or _HERE
        self.jsonl_path = os.path.join(self.base_dir, "counter_shadow.jsonl")
        self.open_path = os.path.join(self.base_dir, "counter_shadow_open.json")
        self._lock = threading.Lock()
        self._open = {}       # symbol -> vị thế ảo
        self._pending = {}    # symbol -> tín hiệu chờ khớp open nến M1 sau
        self._cooldown = {}   # symbol -> ts được mở lại
        self._last_eval_ts = {}
        self._load()

    # ------------------------------------------------------------ lưu trữ
    def _load(self):
        try:
            with open(self.open_path, "r", encoding="utf-8") as f:
                snap = json.load(f)
            self._open = {p["symbol"]: p for p in snap.get("open", [])}
            self._pending = {p["symbol"]: p for p in snap.get("pending", [])}
            self._cooldown = {k: int(v) for k, v in snap.get("cooldown", {}).items()}
        except Exception:
            pass

    def _save(self):
        try:
            tmp = self.open_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"open": list(self._open.values()),
                           "pending": list(self._pending.values()),
                           "cooldown": self._cooldown}, f, ensure_ascii=False)
            os.replace(tmp, self.open_path)
        except Exception:
            pass

    def load_closed(self):
        rows = []
        try:
            with open(self.jsonl_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            rows.append(json.loads(line))
                        except Exception:
                            continue
        except FileNotFoundError:
            pass
        seen, uniq = set(), []
        for r in rows:
            if r.get("id") in seen:
                continue
            seen.add(r.get("id"))
            uniq.append(r)
        return uniq

    # ------------------------------------------------------------ đánh giá
    def evaluate(self, symbol, info):
        """Gọi mỗi vòng quét với info từ Scanner.score_of (có m3/m5/m60 ctx)."""
        ts = info.get("ts")
        m5, m3, m60 = info.get("m5_ctx"), info.get("m3_ctx"), info.get("m60_ctx")
        if not ts or not m5 or self._last_eval_ts.get(symbol) == ts:
            return
        self._last_eval_ts[symbol] = ts
        with self._lock:
            if symbol in self._open or symbol in self._pending:
                return
            if ts < self._cooldown.get(symbol, 0):
                return
            atr = info.get("atr_m5")
            if not atr:
                return
            for direction in ("long", "short"):
                if not _extreme_3of3(m5, direction):
                    continue
                trig = []
                if _sweep_m5(m5, direction):
                    trig.append("sweep_m5")
                if _engulfing_m3(m3, direction):
                    trig.append("engulfing_m3")
                if _rsi_divergence_m3(m3, direction):
                    trig.append("rsi_div_m3")
                if not trig:
                    continue
                # cổng M60: xu hướng mạnh chống lệnh -> bỏ
                if m60:
                    ind60 = m60["ind"]
                    adx = (ind60.get("adx") or [None])[-1]
                    m60_dir = info.get("m60_dir")
                    if adx and adx >= 30 and m60_dir not in (None, direction):
                        continue
                ema21 = (m5["ind"].get("e21") or [None])[-1]
                if not ema21:
                    continue
                self._pending[symbol] = {
                    "id": f"ctr-{symbol}-{direction}-{ts}", "symbol": symbol,
                    "dir": direction, "ts_signal": int(ts), "tp_ref": float(ema21),
                    "atr_m5": float(atr), "triggers": trig,
                    "extreme15": (min(m5["l"][-3:]) if direction == "long" else max(m5["h"][-3:])),
                }
                self._save()
                return

    def on_candle(self, symbol, ts, o, h, l, c):
        ts = int(ts)
        closed = []
        with self._lock:
            pen = self._pending.get(symbol)
            if pen and ts > pen["ts_signal"]:
                entry = float(o)
                atr = pen["atr_m5"]
                if pen["dir"] == "long":
                    sl = pen["extreme15"] - 0.3 * atr
                    tp = pen["tp_ref"]
                    rr = (tp - entry) / (entry - sl) if entry > sl else 0
                else:
                    sl = pen["extreme15"] + 0.3 * atr
                    tp = pen["tp_ref"]
                    rr = (entry - tp) / (sl - entry) if sl > entry else 0
                del self._pending[symbol]
                if rr >= 1.0 and abs(entry - sl) > 0:
                    pen.update({"entry": entry, "sl": sl, "tp": tp, "rr": round(rr, 2),
                                "ts_open": ts})
                    self._open[symbol] = pen
                self._save()
            pos = self._open.get(symbol)
            if not pos or ts <= pos["ts_open"]:
                return closed
            exit_p, reason = None, None
            if pos["dir"] == "long":
                if l <= pos["sl"]:
                    exit_p, reason = pos["sl"], "SL"
                elif h >= pos["tp"]:
                    exit_p, reason = pos["tp"], "TP"
            else:
                if h >= pos["sl"]:
                    exit_p, reason = pos["sl"], "SL"
                elif l <= pos["tp"]:
                    exit_p, reason = pos["tp"], "TP"
            if exit_p is None and ts - pos["ts_open"] >= MAX_HOLD_MIN * 60:
                exit_p, reason = float(c), "TIME"
            if exit_p is None:
                return closed
            dist = abs(pos["entry"] - pos["sl"])
            gross_r = ((exit_p - pos["entry"]) / dist) if pos["dir"] == "long" else ((pos["entry"] - exit_p) / dist)
            cost_r = (pos["entry"] * FEE_SLIP_SIDE * 2) / dist if dist else 0
            row = {**pos, "exit": exit_p, "reason": reason, "ts_close": ts,
                   "r": round(gross_r - cost_r, 3), "cost_r": round(cost_r, 3)}
            try:
                with open(self.jsonl_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except Exception:
                pass
            del self._open[symbol]
            self._cooldown[symbol] = ts + COOLDOWN_MIN * 60
            self._save()
            closed.append(row)
        return closed

    def stats(self, rows=None):
        rows = self.load_closed() if rows is None else rows

        def grp(sub):
            if not sub:
                return {"n": 0, "win": 0, "pf": 0, "net_r": 0, "avg_r": 0}
            gp = sum(r["r"] for r in sub if r["r"] > 0)
            gl = -sum(r["r"] for r in sub if r["r"] <= 0)
            return {"n": len(sub),
                    "win": round(100 * sum(1 for r in sub if r["r"] > 0) / len(sub), 1),
                    "pf": round(gp / gl, 2) if gl > 0 else ("∞" if gp > 0 else 0),
                    "net_r": round(sum(r["r"] for r in sub), 2),
                    "avg_r": round(sum(r["r"] for r in sub) / len(sub), 3)}

        return {"all": grp(rows),
                "rr15": grp([r for r in rows if float(r.get("rr", 0)) >= 1.5]),
                "long": grp([r for r in rows if r.get("dir") == "long"]),
                "short": grp([r for r in rows if r.get("dir") == "short"]),
                "open": list(self._open.values())}
