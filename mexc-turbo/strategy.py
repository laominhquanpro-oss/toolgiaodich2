# -*- coding: utf-8 -*-
"""
Chiến lược giao dịch của MEXC TURBO — v2: ĐA CHIẾN LƯỢC + REGIME + CHẤM ĐIỂM

Nguyên tắc:
  - Chỉ xét nến ĐÃ ĐÓNG (không repaint).
  - Trước tiên xác định CHẾ ĐỘ THỊ TRƯỜNG (regime) bằng ADX + độ dốc EMA50
    + vị trí giá so với EMA50 + độ biến động ATR:
        TREND_UP / TREND_DOWN : xu hướng rõ (ADX cao, EMA50 dốc)
        RANGE                 : đi ngang (ADX thấp)
        VOLATILE              : biến động cực đoan, ADX thấp -> đứng ngoài
  - 8 chiến lược, mỗi chiến lược chỉ được bắn trong regime phù hợp:
        Nhóm TREND : ema, breakout, pullback, macd, supertrend
        Nhóm RANGE : meanrev, stoch
        Nhóm SQUEEZE: squeeze (nén Bollinger rồi bung) — bắn khi thoát nén
  - Mỗi tín hiệu có ĐIỂM 0-100. Vào lệnh khi:
        * >= MIN_AGREE chiến lược cùng hướng trên cùng nến/gần nhau, HOẶC
        * 1 chiến lược điểm >= SINGLE_STRONG và regime khớp mạnh.
    -> nhiều lệnh hơn bản cũ nhưng vẫn lọc tín hiệu đơn độc yếu.
  - SL/TP tính LẠI tại thời điểm vào lệnh từ ATR hiện tại (không dùng mức giá
    cũ của phiếu trước), luôn ép RR >= MIN_RR.
"""
import threading
import time
from dataclasses import dataclass, field


# ============================================================ chỉ báo (full-length, None khi chưa đủ)
def ema(vals, n):
    out = [None] * len(vals)
    if len(vals) < n:
        return out
    k = 2.0 / (n + 1)
    out[n - 1] = sum(vals[:n]) / n
    for i in range(n, len(vals)):
        out[i] = vals[i] * k + out[i - 1] * (1 - k)
    return out


def sma(vals, n):
    out = [None] * len(vals)
    s = 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= n:
            s -= vals[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def stdev(vals, n):
    out = [None] * len(vals)
    for i in range(n - 1, len(vals)):
        w = vals[i - n + 1:i + 1]
        m = sum(w) / n
        out[i] = (sum((x - m) ** 2 for x in w) / n) ** 0.5
    return out


def rsi(vals, n=14):
    out = [None] * len(vals)
    if len(vals) < n + 1:
        return out
    gains, losses = [], []
    for i in range(1, len(vals)):
        d = vals[i] - vals[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[:n]) / n
    al = sum(losses[:n]) / n
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n, len(gains)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
        out[i + 1] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def atr(highs, lows, closes, n=14):
    out = [None] * len(closes)
    if len(closes) < n + 1:
        return out
    trs = [0.0]
    for i in range(1, len(closes)):
        trs.append(max(highs[i] - lows[i],
                       abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    out[n] = sum(trs[1:n + 1]) / n
    for i in range(n + 1, len(closes)):
        out[i] = (out[i - 1] * (n - 1) + trs[i]) / n
    return out


def adx(highs, lows, closes, n=14):
    """ADX(14) Wilder + trả kèm +DI/-DI để biết hướng xu hướng."""
    L = len(closes)
    out, pdi_o, mdi_o = [None] * L, [None] * L, [None] * L
    if L < 2 * n + 2:
        return out, pdi_o, mdi_o
    pdm, mdm, trs = [0.0], [0.0], [0.0]
    for i in range(1, L):
        up = highs[i] - highs[i - 1]
        dn = lows[i - 1] - lows[i]
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
        trs.append(max(highs[i] - lows[i],
                       abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    s_tr = sum(trs[1:n + 1]); s_p = sum(pdm[1:n + 1]); s_m = sum(mdm[1:n + 1])
    dxs = {}
    for i in range(n, L):
        if i > n:
            s_tr = s_tr - s_tr / n + trs[i]
            s_p = s_p - s_p / n + pdm[i]
            s_m = s_m - s_m / n + mdm[i]
        if s_tr <= 0:
            continue
        pdi = 100 * s_p / s_tr
        mdi = 100 * s_m / s_tr
        pdi_o[i], mdi_o[i] = pdi, mdi
        s = pdi + mdi
        dxs[i] = 100 * abs(pdi - mdi) / s if s else 0.0
    keys = sorted(dxs)
    if len(keys) < n:
        return out, pdi_o, mdi_o
    first = keys[n - 1]
    out[first] = sum(dxs[k] for k in keys[:n]) / n
    prev = out[first]
    for k in keys[n:]:
        prev = (prev * (n - 1) + dxs[k]) / n
        out[k] = prev
    return out, pdi_o, mdi_o


def macd(vals, fast=12, slow=26, sig=9):
    ef, es = ema(vals, fast), ema(vals, slow)
    line = [None] * len(vals)
    for i in range(len(vals)):
        if ef[i] is not None and es[i] is not None:
            line[i] = ef[i] - es[i]
    filled = [(i, v) for i, v in enumerate(line) if v is not None]
    signal = [None] * len(vals)
    hist = [None] * len(vals)
    if len(filled) >= sig:
        k = 2.0 / (sig + 1)
        seed_i = filled[sig - 1][0]
        signal[seed_i] = sum(v for _, v in filled[:sig]) / sig
        for idx in range(sig, len(filled)):
            i = filled[idx][0]
            signal[i] = filled[idx][1] * k + signal[filled[idx - 1][0]] * (1 - k)
        for i in range(len(vals)):
            if line[i] is not None and signal[i] is not None:
                hist[i] = line[i] - signal[i]
    return line, signal, hist


def stochastic(highs, lows, closes, n=14, d_n=3):
    L = len(closes)
    k_out = [None] * L
    for i in range(n - 1, L):
        hh = max(highs[i - n + 1:i + 1])
        ll = min(lows[i - n + 1:i + 1])
        k_out[i] = 50.0 if hh == ll else 100 * (closes[i] - ll) / (hh - ll)
    d_out = [None] * L
    for i in range(L):
        if i >= 2 and all(k_out[i - j] is not None for j in range(d_n)):
            d_out[i] = sum(k_out[i - j] for j in range(d_n)) / d_n
    return k_out, d_out


def supertrend(highs, lows, closes, n=10, mult=3.0):
    L = len(closes)
    a = atr(highs, lows, closes, n)
    trend = [None] * L     # 1 = up, -1 = down
    line = [None] * L
    fu = fl = None
    for i in range(L):
        if a[i] is None:
            continue
        mid = (highs[i] + lows[i]) / 2
        bu, bl = mid + mult * a[i], mid - mult * a[i]
        if fu is None:
            fu, fl = bu, bl
            trend[i] = 1 if closes[i] >= mid else -1
            line[i] = fl if trend[i] == 1 else fu
            continue
        fu = bu if (bu < fu or closes[i - 1] > fu) else fu
        fl = bl if (bl > fl or closes[i - 1] < fl) else fl
        prev = trend[i - 1] if trend[i - 1] is not None else 1
        if prev == 1:
            trend[i] = -1 if closes[i] < fl else 1
        else:
            trend[i] = 1 if closes[i] > fu else -1
        line[i] = fl if trend[i] == 1 else fu
    return trend, line


def _pct_rank(vals, i, window=100):
    """Phần trăm phân vị của vals[i] trong `window` giá trị gần nhất (0-100)."""
    if vals[i] is None:
        return None
    seg = [v for v in vals[max(0, i - window + 1):i + 1] if v is not None]
    if len(seg) < 20:
        return None
    return 100.0 * sum(1 for v in seg if v <= vals[i]) / len(seg)


# ============================================================ REGIME — xác định xu hướng thị trường
def detect_regime(ind, i):
    """
    Trả về dict: name, direction ('long'/'short'/None), strength 0-100, diag.
    TREND_UP/DOWN: ADX>=22 và EMA50 dốc cùng hướng giá.
    RANGE: ADX<20 hoặc EMA50 phẳng.
    VOLATILE: ATR ở phân vị >=92 mà ADX<22 (biến động hỗn loạn) -> tránh giao dịch.
    Vùng xám ADX 20-22: xếp theo độ dốc EMA50, strength thấp.
    """
    adx_v = ind["adx"][i]
    e50, a = ind["e50"], ind["atr"]
    price = ind["c"][i]
    if adx_v is None or e50[i] is None or a[i] is None or i < 10 or e50[i - 5] is None:
        return {"name": "UNKNOWN", "direction": None, "strength": 0,
                "diag": "chưa đủ dữ liệu regime"}
    slope = (e50[i] - e50[i - 5]) / a[i]          # độ dốc EMA50 chuẩn hóa theo ATR
    atr_pct = _pct_rank(a, i, 100)
    above = price > e50[i]
    trend_dir = "long" if (above and slope > 0.05) else ("short" if (not above and slope < -0.05) else None)
    if atr_pct is not None and atr_pct >= 92 and adx_v < 22:
        return {"name": "VOLATILE", "direction": None, "strength": 0,
                "diag": f"ATR phân vị {atr_pct:.0f}%, ADX {adx_v:.0f} — hỗn loạn, đứng ngoài"}
    if adx_v >= 22 and trend_dir:
        strength = min(100, 40 + (adx_v - 22) * 2 + abs(slope) * 40)
        return {"name": "TREND_UP" if trend_dir == "long" else "TREND_DOWN",
                "direction": trend_dir, "strength": round(strength),
                "diag": f"ADX {adx_v:.0f}, EMA50 dốc {slope:+.2f} ATR, giá {'trên' if above else 'dưới'} EMA50"}
    if adx_v < 20 or trend_dir is None:
        strength = min(100, 70 - adx_v) if adx_v < 20 else 30
        return {"name": "RANGE", "direction": None, "strength": round(max(strength, 10)),
                "diag": f"ADX {adx_v:.0f}, EMA50 dốc {slope:+.2f} ATR — đi ngang"}
    # ADX 20-22 có hướng: trend yếu
    return {"name": "TREND_UP" if trend_dir == "long" else "TREND_DOWN",
            "direction": trend_dir, "strength": 35,
            "diag": f"ADX {adx_v:.0f} (trend yếu), EMA50 dốc {slope:+.2f} ATR"}


# ============================================================ cấu trúc
@dataclass
class Signal:
    symbol: str
    direction: str          # 'long' | 'short'
    entry: float
    sl: float
    tp: float
    atr: float
    rsi: float
    timeframe: str
    ts: float
    by: str = field(default="")        # "pullback+macd"
    regime: str = field(default="")
    score: float = field(default=0.0)


class KlineCache:
    def __init__(self, max_age=60):
        self.max_age = max_age
        self.lock = threading.Lock()
        self._data = {}

    def put(self, symbol, interval, klines):
        with self.lock:
            self._data[symbol] = (time.time(), interval, klines)

    def get(self, symbol, interval, max_age=None):
        age = self.max_age if max_age is None else max_age
        with self.lock:
            item = self._data.get(symbol)
        if not item:
            return None
        ts, iv, kl = item
        if iv != interval or time.time() - ts > age:
            return None
        return kl


class ConsensusBook:
    """Sổ phiếu theo (cặp, hướng). Lưu hệ số ATR của SL/TP, KHÔNG lưu giá tuyệt đối
    -> khi vào lệnh tính lại mức giá từ ATR/entry hiện tại."""

    def __init__(self, window_sec):
        self.window = window_sec
        self.votes = {}   # (symbol, dir) -> {name: (candle_ts, sl_mult, tp_mult, score)}

    def add(self, symbol, direction, name, candle_ts, sl_mult, tp_mult, score):
        key = (symbol, direction)
        box = self.votes.setdefault(key, {})
        box[name] = (candle_ts, sl_mult, tp_mult, score)
        stale = [k for k, v in box.items() if candle_ts - v[0] > self.window]
        for k in stale:
            box.pop(k, None)
        return len(box), sorted(box)

    def peek(self, symbol, direction):
        return self.votes.get((symbol, direction), {})

    def consume(self, symbol, direction):
        self.votes.pop((symbol, direction), None)


# ============================================================ SL/TP chung
def _levels(client, symbol, direction, entry, atr_v, sl_mult, tp_mult, min_rr):
    try:
        if direction == "long":
            sl = client.round_price(symbol, entry - sl_mult * atr_v)
            tp = client.round_price(symbol, entry + tp_mult * atr_v)
        else:
            sl = client.round_price(symbol, entry + sl_mult * atr_v)
            tp = client.round_price(symbol, entry - tp_mult * atr_v)
    except Exception:
        return None, None
    risk = abs(entry - sl)
    if risk <= 0:
        return None, None
    if (direction == "long" and not (sl < entry < tp)) or \
       (direction == "short" and not (tp < entry < sl)):
        return None, None
    if abs(tp - entry) / risk < min_rr:
        if direction == "long":
            tp = client.round_price(symbol, entry + min_rr * risk)
        else:
            tp = client.round_price(symbol, entry - min_rr * risk)
        if abs(tp - entry) / risk < min_rr:
            return None, None
    return sl, tp


# ============================================================ các chiến lược
# Mỗi hàm trả về (direction, sl_mult, tp_mult, diag, score) — direction None nếu không bắn.
def _trend_ok(ctx, direction):
    rg = ctx["regime"]
    return rg["direction"] == direction and rg["name"] in ("TREND_UP", "TREND_DOWN")


def _sig_ema(ctx):
    """EMA9/21 cross theo xu hướng EMA50 + RSI + volume. [TREND]"""
    c, ind, i = ctx["c"], ctx["ind"], ctx["i"]
    e9, e21, e50 = ind["e9"], ind["e21"], ind["e50"]
    r, vs = ind["rsi"], ind["vsma"]
    if None in (e9[i], e21[i], e50[i], r[i], vs[i]) or i < 1:
        return None, None, None, "thiếu dữ liệu", 0
    price, rsi_v = c[i], r[i]
    vol_ok = ctx["v"][i] >= 0.8 * vs[i]
    cross_up = e9[i - 1] <= e21[i - 1] and e9[i] > e21[i]
    cross_dn = e9[i - 1] >= e21[i - 1] and e9[i] < e21[i]
    diag = f"RSI {rsi_v:.0f}, e9/e21 {'>' if e9[i] > e21[i] else '<'}, vol {'ok' if vol_ok else 'yếu'}"
    cfg = ctx["cfg"]
    if cross_up and price > e50[i] and vol_ok and 48 <= rsi_v <= 72 and _trend_ok(ctx, "long"):
        return "long", cfg.sl_atr, cfg.tp_atr, diag, 60 + min(20, (rsi_v - 48))
    if cross_dn and price < e50[i] and vol_ok and 28 <= rsi_v <= 52 and _trend_ok(ctx, "short"):
        return "short", cfg.sl_atr, cfg.tp_atr, diag, 60 + min(20, (52 - rsi_v))
    return None, None, None, diag, 0


def _sig_breakout(ctx):
    """Đóng nến vượt Donchian(20) + volume, chỉ khi regime TREND cùng hướng. [TREND]"""
    c, h, l, v, i = ctx["c"], ctx["h"], ctx["l"], ctx["v"], ctx["i"]
    ind = ctx["ind"]
    if i < 21 or ind["vsma"][i] is None:
        return None, None, None, "chưa đủ nến", 0
    price = c[i]
    don_hi = max(h[i - 20:i]); don_lo = min(l[i - 20:i])
    vol_ratio = v[i] / ind["vsma"][i] if ind["vsma"][i] else 0
    diag = f"đóng {price:.4g} | Donchian20 {don_lo:.4g}–{don_hi:.4g} | vol {vol_ratio:.1f}x"
    cfg = ctx["cfg"]
    atr_v = ind["atr"][i] or 0
    if vol_ratio >= 1.3 and price > don_hi + 0.15 * atr_v and _trend_ok(ctx, "long"):
        return "long", cfg.sl_atr, 3.0, diag, 65 + min(25, vol_ratio * 10)
    if vol_ratio >= 1.3 and price < don_lo - 0.15 * atr_v and _trend_ok(ctx, "short"):
        return "short", cfg.sl_atr, 3.0, diag, 65 + min(25, vol_ratio * 10)
    return None, None, None, diag, 0


def _sig_pullback(ctx):
    """Trend mạnh: giá hồi về EMA21 rồi bật lại theo xu hướng. [TREND]"""
    c, l, h, ind, i = ctx["c"], ctx["l"], ctx["h"], ctx["ind"], ctx["i"]
    e9, e21, r, a = ind["e9"], ind["e21"], ind["rsi"], ind["atr"]
    if None in (e9[i], e21[i], r[i], a[i]) or i < 4:
        return None, None, None, "thiếu dữ liệu", 0
    price, atr_v, rsi_v = c[i], a[i], r[i]
    if None in (e9[i - 1], r[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    touched_long = any(l[j] <= e21[j] + 0.25 * a[j] for j in range(i - 3, i + 1) if e21[j] and a[j])
    touched_short = any(h[j] >= e21[j] - 0.25 * a[j] for j in range(i - 3, i + 1) if e21[j] and a[j])
    # nến bật lại: đóng cắt ngược qua EMA9 + RSI quay đầu
    bounce_long = c[i - 1] <= e9[i - 1] and price > e9[i] and rsi_v > r[i - 1]
    bounce_short = c[i - 1] >= e9[i - 1] and price < e9[i] and rsi_v < r[i - 1]
    diag = f"giá {price:.4g}, EMA21 {e21[i]:.4g}, RSI {rsi_v:.0f}"
    if _trend_ok(ctx, "long") and touched_long and bounce_long and e9[i] > e21[i] and 42 <= rsi_v <= 68:
        return "long", 1.2, 3.0, diag, 72 + ctx["regime"]["strength"] * 0.2
    if _trend_ok(ctx, "short") and touched_short and bounce_short and e9[i] < e21[i] and 32 <= rsi_v <= 58:
        return "short", 1.2, 3.0, diag, 72 + ctx["regime"]["strength"] * 0.2
    return None, None, None, diag, 0


def _sig_macd(ctx):
    """MACD histogram đổi dấu cùng xu hướng EMA50. [TREND]"""
    ind, i, c = ctx["ind"], ctx["i"], ctx["c"]
    line, hist, e50, a = ind["macd"], ind["macd_hist"], ind["e50"], ind["atr"]
    if None in (line[i], hist[i], hist[i - 1], e50[i], a[i]) or i < 1:
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"MACD {line[i]:.4g}, hist {hist[i]:.4g}"
    strength = min(25, abs(hist[i]) / a[i] * 100) if a[i] else 0
    if hist[i - 1] <= 0 < hist[i] and line[i] > 0 and c[i] > e50[i] and _trend_ok(ctx, "long"):
        return "long", 1.4, 2.8, diag, 60 + strength
    if hist[i - 1] >= 0 > hist[i] and line[i] < 0 and c[i] < e50[i] and _trend_ok(ctx, "short"):
        return "short", 1.4, 2.8, diag, 60 + strength
    return None, None, None, diag, 0


def _sig_supertrend(ctx):
    """Supertrend(10,3) lật chiều + volume không yếu. [TREND]"""
    ind, i = ctx["ind"], ctx["i"]
    st, vs = ind["supertrend"], ind["vsma"]
    if st[i] is None or st[i - 1] is None or vs[i] is None or i < 1:
        return None, None, None, "thiếu dữ liệu", 0
    vol_ok = ctx["v"][i] >= 0.7 * vs[i]
    diag = f"Supertrend {'UP' if st[i] == 1 else 'DOWN'}, vol {'ok' if vol_ok else 'yếu'}"
    if st[i - 1] == -1 and st[i] == 1 and vol_ok and _trend_ok(ctx, "long"):
        return "long", 1.6, 3.2, diag, 72
    if st[i - 1] == 1 and st[i] == -1 and vol_ok and _trend_ok(ctx, "short"):
        return "short", 1.6, 3.2, diag, 72
    return None, None, None, diag, 0


def _sig_squeeze(ctx):
    """Bollinger nén (bandwidth phân vị thấp) rồi đóng nến bung ra ngoài dải + volume. [SQUEEZE]"""
    c, v, ind, i = ctx["c"], ctx["v"], ctx["ind"], ctx["i"]
    mid, sd, vs = ind["sma20"], ind["sd20"], ind["vsma"]
    if None in (mid[i], sd[i], vs[i]) or sd[i] <= 0:
        return None, None, None, "thiếu dữ liệu", 0
    bw = ind.get("bw") or [(2 * 2 * sd[j] / mid[j]) if (sd[j] is not None and mid[j]) else None
          for j in range(len(c))]
    bw_pct = _pct_rank(bw, i - 1, 60)
    upper = mid[i] + 2 * sd[i]; lower = mid[i] - 2 * sd[i]
    vol_ratio = v[i] / vs[i] if vs[i] else 0
    diag = f"BB width phân vị {bw_pct if bw_pct is None else round(bw_pct)}%, vol {vol_ratio:.1f}x"
    if bw_pct is None or bw_pct > 25 or vol_ratio < 1.2 or ctx["regime"]["name"] == "VOLATILE":
        return None, None, None, diag, 0
    if c[i] > upper:
        return "long", 1.3, 2.6, diag, 70 + min(20, vol_ratio * 8)
    if c[i] < lower:
        return "short", 1.3, 2.6, diag, 70 + min(20, vol_ratio * 8)
    return None, None, None, diag, 0


def _sig_meanrev(ctx):
    """RSI cực trị + đóng ngoài Bollinger khi RANGE. TP về giữa dải (không ép RR quá mức). [RANGE]"""
    c, ind, i = ctx["c"], ctx["ind"], ctx["i"]
    r, a, mid, sd = ind["rsi"], ind["atr"], ind["sma20"], ind["sd20"]
    if None in (r[i], a[i], mid[i], sd[i]):
        return None, None, None, "thiếu dữ liệu", 0
    price, atr_v, rsi_v = c[i], a[i], r[i]
    upper = mid[i] + 2 * sd[i]; lower = mid[i] - 2 * sd[i]
    diag = f"RSI {rsi_v:.0f}, BB {lower:.4g}/{upper:.4g}, regime {ctx['regime']['name']}"
    if ctx["regime"]["name"] != "RANGE":
        return None, None, None, diag, 0
    if price < lower and rsi_v <= 30:
        tp_mult = max(1.0, (mid[i] - price) / atr_v)
        return "long", 1.2, tp_mult, diag, 65 + (30 - rsi_v)
    if price > upper and rsi_v >= 70:
        tp_mult = max(1.0, (price - mid[i]) / atr_v)
        return "short", 1.2, tp_mult, diag, 65 + (rsi_v - 70)
    return None, None, None, diag, 0


def _sig_stoch(ctx):
    """Stochastic cắt lên từ vùng quá bán / cắt xuống từ quá mua khi RANGE. [RANGE]"""
    ind, i = ctx["ind"], ctx["i"]
    k, d = ind["stoch_k"], ind["stoch_d"]
    if None in (k[i], d[i], k[i - 1], d[i - 1]) or i < 1:
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"Stoch K {k[i]:.0f} / D {d[i]:.0f}, regime {ctx['regime']['name']}"
    if ctx["regime"]["name"] != "RANGE":
        return None, None, None, diag, 0
    if k[i - 1] <= d[i - 1] and k[i] > d[i] and k[i] < 22:
        return "long", 1.1, 1.8, diag, 62 + (22 - k[i]) * 0.5
    if k[i - 1] >= d[i - 1] and k[i] < d[i] and k[i] > 78:
        return "short", 1.1, 1.8, diag, 62 + (k[i] - 78) * 0.5
    return None, None, None, diag, 0


IMPLS = {
    "ema": _sig_ema,
    "breakout": _sig_breakout,
    "pullback": _sig_pullback,
    "macd": _sig_macd,
    "supertrend": _sig_supertrend,
    "squeeze": _sig_squeeze,
    "meanrev": _sig_meanrev,
    "stoch": _sig_stoch,
}
ALL_STRATEGIES = tuple(IMPLS)


# ============================================================ Scanner
class Scanner:
    def __init__(self, cfg, client):
        self.cfg = cfg
        self.client = client
        self.cache = KlineCache()
        names = [n for n in getattr(cfg, "strategies", ALL_STRATEGIES) if n in IMPLS]
        self.names = names or list(ALL_STRATEGIES)
        self.need = max(1, min(cfg.min_agree, len(self.names)))
        self.single_strong = getattr(cfg, "single_strong", 82.0)
        self.book = ConsensusBook(cfg.confirm_window_min * 60)
        self._done = {}
        self._lock = threading.Lock()

    def get_klines(self, symbol, use_cache=True):
        if use_cache:
            cached = self.cache.get(symbol, self.cfg.timeframe)
            if cached:
                return cached
        kl = self.client.get_klines(symbol, self.cfg.timeframe, limit=300)
        self.cache.put(symbol, self.cfg.timeframe, kl)
        return kl

    def _prepare(self, symbol):
        try:
            kl = self.get_klines(symbol, use_cache=True)
            times = [int(t) for t in kl["time"]]
            c = [float(x) for x in kl["close"]][:-1]
            h = [float(x) for x in kl["high"]][:-1]
            l = [float(x) for x in kl["low"]][:-1]
            v = [float(x) for x in kl["vol"]][:-1]
        except Exception:
            return None
        if len(c) < 80:
            return None
        closed_ts = times[-2]
        adx_v, pdi, mdi = adx(h, l, c, 14)
        m_line, _m_sig, m_hist = macd(c)
        st_trend, _st_line = supertrend(h, l, c, 10, 3.0)
        sk, sd_ = stochastic(h, l, c, 14, 3)
        ind = {
            "c": c, "e9": ema(c, 9), "e21": ema(c, 21), "e50": ema(c, 50),
            "rsi": rsi(c, 14), "atr": atr(h, l, c, 14),
            "vsma": sma(v, 20), "sma20": sma(c, 20), "sd20": stdev(c, 20),
            "adx": adx_v, "pdi": pdi, "mdi": mdi,
            "macd": m_line, "macd_hist": m_hist,
            "supertrend": st_trend, "stoch_k": sk, "stoch_d": sd_,
        }
        i = len(c) - 1
        regime = detect_regime(ind, i)
        ctx = {"c": c, "h": h, "l": l, "v": v, "i": i, "symbol": symbol,
               "ind": ind, "client": self.client, "cfg": self.cfg, "regime": regime}
        return ctx, closed_ts

    def evaluate(self, ctx):
        """Chạy mọi chiến lược trên ctx -> list (name, direction, sl_mult, tp_mult, diag, score)."""
        out = []
        for name in self.names:
            try:
                direction, sl_m, tp_m, diag, score = IMPLS[name](ctx)
            except Exception as e:  # noqa: BLE001
                out.append((name, None, None, None, f"lỗi: {e}", 0))
                continue
            out.append((name, direction, sl_m, tp_m, diag, score))
        return out

    def scan(self, watchlist):
        events = []
        for sym in watchlist:
            prep = self._prepare(sym)
            if not prep:
                continue
            ctx, closed_ts = prep
            if ctx["regime"]["name"] in ("VOLATILE", "UNKNOWN"):
                continue
            fired = []
            for name, direction, sl_m, tp_m, _diag, score in self.evaluate(ctx):
                with self._lock:
                    if self._done.get((sym, name)) == closed_ts:
                        continue
                    self._done[(sym, name)] = closed_ts
                if direction:
                    fired.append((name, direction, sl_m, tp_m, score))
            for name, direction, sl_m, tp_m, score in fired:
                agree, names = self.book.add(sym, direction, name, closed_ts, sl_m, tp_m, score)
                events.append(("vote", sym, direction, name, agree, self.need))
                strong_single = score >= self.single_strong
                if agree >= self.need or strong_single:
                    sig = self._consensus_signal(ctx, direction, names)
                    self.book.consume(sym, direction)
                    if sig:
                        events.append(("signal", sig))
        return events

    def _consensus_signal(self, ctx, direction, names):
        votes = self.book.peek(ctx["symbol"], direction)
        if not votes:
            return None
        entry = ctx["c"][ctx["i"]]
        atr_v = ctx["ind"]["atr"][ctx["i"]]
        if not atr_v:
            return None
        # SL bảo thủ nhất (hệ số ATR lớn nhất), TP trung bình có trọng số điểm — tính lại tại entry hiện tại
        sl_mult = max(v[1] for v in votes.values())
        tot = sum(v[3] for v in votes.values()) or 1.0
        tp_mult = sum(v[2] * v[3] for v in votes.values()) / tot
        score = min(100.0, max(v[3] for v in votes.values()) + 6 * (len(votes) - 1))
        sl, tp = _levels(self.client, ctx["symbol"], direction, entry, atr_v,
                         sl_mult, tp_mult, self.cfg.min_rr)
        if sl is None:
            return None
        rsi_v = ctx["ind"]["rsi"][ctx["i"]] or 50.0
        return Signal(symbol=ctx["symbol"], direction=direction, entry=entry,
                      sl=sl, tp=tp, atr=atr_v, rsi=rsi_v,
                      timeframe=self.cfg.timeframe, ts=time.time(),
                      by="+".join(names), regime=ctx["regime"]["name"], score=score)

    def report(self, symbol):
        prep = self._prepare(symbol)
        if not prep:
            return None
        ctx, _ = prep
        rows = [(name, direction, f"{diag} | điểm {score:.0f}" if direction else diag)
                for name, direction, _s, _t, diag, score in self.evaluate(ctx)]
        rg = ctx["regime"]
        rows.insert(0, ("regime", rg["direction"],
                        f"{rg['name']} (mạnh {rg['strength']}/100) — {rg['diag']}"))
        return rows
