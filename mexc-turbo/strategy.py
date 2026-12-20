# -*- coding: utf-8 -*-
"""
MEXC TURBO v3 — 100 CHIẾN LƯỢC × REGIME × ĐỒNG THUẬN THEO HỌ

Kiến trúc:
  1. REGIME: xác định trạng thái thị trường bằng ADX + độ dốc EMA50 + ATR
     -> TREND_UP / TREND_DOWN / RANGE / VOLATILE (VOLATILE = đứng ngoài).
  2. THƯ VIỆN 100 CHIẾN LƯỢC (strategies_lib.py) thuộc 12 họ: trend, momentum,
     breakout, pullback, structure, meanrev, news (đánh tin), divergence,
     pattern, stat, session, composite. Mỗi chiến lược chỉ bắn trong regime
     phù hợp với họ của nó.
  3. ĐỒNG THUẬN THEO HỌ: phiếu được gom theo họ — nhiều biến thể tương quan
     của cùng một họ chỉ tính 1 phiếu họ (điểm cao nhất). Vào lệnh khi:
       • ≥ MIN_AGREE HỌ khác nhau đồng thuận cùng hướng, HOẶC
       • 1 họ đạt điểm ≥ SINGLE_STRONG và regime khớp mạnh.
  4. SL/TP tính lại tại thời điểm vào lệnh từ ATR hiện tại, ép RR ≥ MIN_RR.
  Chỉ xét nến ĐÃ ĐÓNG — không repaint.
"""
import os
import threading
import time
from dataclasses import dataclass, field

import strategies_lib as LIB


# ============================================================ chỉ báo cơ bản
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
    trend = [None] * L
    fu = fl = None
    for i in range(L):
        if a[i] is None:
            continue
        mid = (highs[i] + lows[i]) / 2
        bu, bl = mid + mult * a[i], mid - mult * a[i]
        if fu is None:
            fu, fl = bu, bl
            trend[i] = 1 if closes[i] >= mid else -1
            continue
        fu = bu if (bu < fu or closes[i - 1] > fu) else fu
        fl = bl if (bl > fl or closes[i - 1] < fl) else fl
        prev = trend[i - 1] if trend[i - 1] is not None else 1
        if prev == 1:
            trend[i] = -1 if closes[i] < fl else 1
        else:
            trend[i] = 1 if closes[i] > fu else -1
    return trend


# ============================================================ chỉ báo bổ sung v3
def cci(highs, lows, closes, n=20):
    L = len(closes)
    tp = [(highs[i] + lows[i] + closes[i]) / 3 for i in range(L)]
    out = [None] * L
    for i in range(n - 1, L):
        w = tp[i - n + 1:i + 1]
        m = sum(w) / n
        md = sum(abs(x - m) for x in w) / n
        out[i] = (tp[i] - m) / (0.015 * md) if md else 0.0
    return out


def williams_r(highs, lows, closes, n=14):
    L = len(closes)
    out = [None] * L
    for i in range(n - 1, L):
        hh = max(highs[i - n + 1:i + 1]); ll = min(lows[i - n + 1:i + 1])
        out[i] = -50.0 if hh == ll else -100 * (hh - closes[i]) / (hh - ll)
    return out


def mfi(highs, lows, closes, vols, n=14):
    L = len(closes)
    out = [None] * L
    tp = [(highs[i] + lows[i] + closes[i]) / 3 for i in range(L)]
    for i in range(n, L):
        pos = neg = 0.0
        for j in range(i - n + 1, i + 1):
            mf = tp[j] * vols[j]
            if tp[j] > tp[j - 1]:
                pos += mf
            elif tp[j] < tp[j - 1]:
                neg += mf
        out[i] = 100.0 if neg == 0 else 100 - 100 / (1 + pos / neg)
    return out


def aroon(highs, lows, n=25):
    L = len(highs)
    up, dn = [None] * L, [None] * L
    for i in range(n, L):
        wh = highs[i - n:i + 1]; wl = lows[i - n:i + 1]
        up[i] = 100 * (n - (n - wh.index(max(wh)))) / n
        dn[i] = 100 * (n - (n - wl.index(min(wl)))) / n
    return up, dn


def psar(highs, lows, closes, step=0.02, max_step=0.2):
    L = len(closes)
    trend = [None] * L
    if L < 3:
        return trend
    up = closes[1] >= closes[0]
    sar = lows[0] if up else highs[0]
    ep = highs[1] if up else lows[1]
    af = step
    trend[1] = 1 if up else -1
    for i in range(2, L):
        sar = sar + af * (ep - sar)
        if up:
            sar = min(sar, lows[i - 1], lows[i - 2])
            if closes[i] < sar:
                up = False; sar = ep; ep = lows[i]; af = step
            else:
                if highs[i] > ep:
                    ep = highs[i]; af = min(af + step, max_step)
        else:
            sar = max(sar, highs[i - 1], highs[i - 2])
            if closes[i] > sar:
                up = True; sar = ep; ep = highs[i]; af = step
            else:
                if lows[i] < ep:
                    ep = lows[i]; af = min(af + step, max_step)
        trend[i] = 1 if up else -1
    return trend


def ichimoku(highs, lows, closes):
    L = len(closes)
    tenkan, kijun = [None] * L, [None] * L
    cloud_a, cloud_b = [None] * L, [None] * L
    for i in range(L):
        if i >= 8:
            tenkan[i] = (max(highs[i - 8:i + 1]) + min(lows[i - 8:i + 1])) / 2
        if i >= 25:
            kijun[i] = (max(highs[i - 25:i + 1]) + min(lows[i - 25:i + 1])) / 2
        if i >= 51 and tenkan[i - 26] is not None and kijun[i - 26] is not None:
            cloud_a[i] = (tenkan[i - 26] + kijun[i - 26]) / 2
            cloud_b[i] = (max(highs[i - 77:i - 25]) + min(lows[i - 77:i - 25])) / 2 if i >= 77 else None
    return tenkan, kijun, cloud_a, cloud_b


def hull_ma(vals, n=16):
    half = max(2, n // 2)
    root = max(2, int(n ** 0.5))
    wma = lambda v, k: _wma(v, k)
    diff = [None] * len(vals)
    a, b = wma(vals, half), wma(vals, n)
    for i in range(len(vals)):
        if a[i] is not None and b[i] is not None:
            diff[i] = 2 * a[i] - b[i]
    filled = [x for x in diff if x is not None]
    if not filled:
        return [None] * len(vals)
    start = next(i for i, x in enumerate(diff) if x is not None)
    seg = _wma(filled, root)
    out = [None] * len(vals)
    for j, v in enumerate(seg):
        out[start + j] = v
    return out


def _wma(vals, n):
    out = [None] * len(vals)
    wsum = n * (n + 1) / 2
    for i in range(n - 1, len(vals)):
        out[i] = sum(vals[i - n + 1 + j] * (j + 1) for j in range(n)) / wsum
    return out


def tema(vals, n=21):
    e1 = ema(vals, n)
    f1 = [x for x in e1 if x is not None]
    if not f1:
        return [None] * len(vals)
    s1 = next(i for i, x in enumerate(e1) if x is not None)
    e2s = ema(f1, n)
    f2 = [x for x in e2s if x is not None]
    if not f2:
        return [None] * len(vals)
    s2 = s1 + next(i for i, x in enumerate(e2s) if x is not None)
    e3s = ema(f2, n)
    out = [None] * len(vals)
    for j, v in enumerate(e3s):
        if v is not None:
            i = s2 + j
            out[i] = 3 * e1[i] - 3 * e2s[j + (s2 - s1)] + v if e2s[j + (s2 - s1)] is not None else None
    return out


def kama(vals, n=10):
    L = len(vals)
    out = [None] * L
    if L < n + 1:
        return out
    out[n] = vals[n]
    for i in range(n + 1, L):
        change = abs(vals[i] - vals[i - n])
        vol = sum(abs(vals[j] - vals[j - 1]) for j in range(i - n + 1, i + 1)) or 1e-9
        er = change / vol
        sc = (er * (2 / 3 - 2 / 31) + 2 / 31) ** 2
        out[i] = out[i - 1] + sc * (vals[i] - out[i - 1])
    return out


def linreg(vals, n=20):
    L = len(vals)
    mid, slope = [None] * L, [None] * L
    sx = sum(range(n)); sxx = sum(j * j for j in range(n))
    den = n * sxx - sx * sx
    for i in range(n - 1, L):
        w = vals[i - n + 1:i + 1]
        sy = sum(w); sxy = sum(j * w[j] for j in range(n))
        b = (n * sxy - sx * sy) / den
        a = (sy - b * sx) / n
        mid[i] = a + b * (n - 1)
        slope[i] = b
    return mid, slope


def obv(closes, vols):
    out = [0.0] * len(closes)
    for i in range(1, len(closes)):
        d = 1 if closes[i] > closes[i - 1] else (-1 if closes[i] < closes[i - 1] else 0)
        out[i] = out[i - 1] + d * vols[i]
    return out


def swings(highs, lows, k=2):
    L = len(highs)
    shi, slo = [None] * L, [None] * L
    last_hi = last_lo = None
    for i in range(k, L - k):
        if highs[i] == max(highs[i - k:i + k + 1]):
            last_hi = highs[i]
        if lows[i] == min(lows[i - k:i + k + 1]):
            last_lo = lows[i]
        shi[i + k] = last_hi
        slo[i + k] = last_lo
    for i in range(1, L):
        if shi[i] is None:
            shi[i] = shi[i - 1]
        if slo[i] is None:
            slo[i] = slo[i - 1]
    return shi, slo


def chandelier(highs, lows, closes, n=22, mult=3.0):
    L = len(closes)
    a = atr(highs, lows, closes, n)
    trend = [None] * L
    cur = None
    for i in range(L):
        if a[i] is None or i < n:
            continue
        hh = max(highs[i - n + 1:i + 1]); ll = min(lows[i - n + 1:i + 1])
        long_stop = hh - mult * a[i]
        short_stop = ll + mult * a[i]
        if cur is None:
            cur = 1 if closes[i] > (hh + ll) / 2 else -1
        elif cur == 1 and closes[i] < long_stop:
            cur = -1
        elif cur == -1 and closes[i] > short_stop:
            cur = 1
        trend[i] = cur
    return trend


def vol_zscore(vols, n=50):
    L = len(vols)
    out = [None] * L
    for i in range(n - 1, L):
        w = vols[i - n + 1:i + 1]
        m = sum(w) / n
        sd = (sum((x - m) ** 2 for x in w) / n) ** 0.5
        out[i] = (vols[i] - m) / sd if sd else 0.0
    return out


def vwap_rolling(highs, lows, closes, vols, n=48):
    L = len(closes)
    out = [None] * L
    tp = [(highs[i] + lows[i] + closes[i]) / 3 for i in range(L)]
    for i in range(n - 1, L):
        num = sum(tp[j] * vols[j] for j in range(i - n + 1, i + 1))
        den = sum(vols[j] for j in range(i - n + 1, i + 1))
        out[i] = num / den if den else None
    return out


def _pct_rank(vals, i, window=100):
    if vals[i] is None:
        return None
    seg = [v for v in vals[max(0, i - window + 1):i + 1] if v is not None]
    if len(seg) < 20:
        return None
    return 100.0 * sum(1 for v in seg if v <= vals[i]) / len(seg)


def build_indicators(o, h, l, c, v):
    adx_v, pdi, mdi = adx(h, l, c, 14)
    m_line, _ms, m_hist = macd(c, 12, 26, 9)
    m2_line, _ms2, m2_hist = macd(c, 8, 17, 9)
    sk, sdv = stochastic(h, l, c, 14, 3)
    tk, kj, ca, cb = ichimoku(h, l, c)
    sma20, sd20 = sma(c, 20), stdev(c, 20)
    bw = [(4 * sd20[j] / sma20[j]) if (sd20[j] is not None and sma20[j]) else None
          for j in range(len(c))]
    a14 = atr(h, l, c, 14)
    e20 = ema(c, 20)
    kelt_mid = e20
    kelt_up = [(e20[j] + 2 * a14[j]) if (e20[j] is not None and a14[j] is not None) else None for j in range(len(c))]
    kelt_lo = [(e20[j] - 2 * a14[j]) if (e20[j] is not None and a14[j] is not None) else None for j in range(len(c))]
    lr_mid, lr_slope_raw = linreg(c, 20)
    lr_slope = [(lr_slope_raw[j] / a14[j]) if (lr_slope_raw[j] is not None and a14[j]) else None
                for j in range(len(c))]
    ar_up, ar_dn = aroon(h, l, 25)
    shi, slo = swings(h, l, 2)
    roc = [None] * len(c)
    for i in range(10, len(c)):
        roc[i] = 100 * (c[i] / c[i - 10] - 1) if c[i - 10] else None
    return {
        "c": c,
        "e5": ema(c, 5), "e8": ema(c, 8), "e9": ema(c, 9), "e12": ema(c, 12),
        "e13": ema(c, 13), "e20": e20, "e21": ema(c, 21), "e26": ema(c, 26),
        "e50": ema(c, 50), "e200": ema(c, 200),
        "sma20": sma20, "sma50": sma(c, 50), "sma200": sma(c, 200), "sd20": sd20, "bw": bw,
        "rsi": rsi(c, 14), "rsi2": rsi(c, 2), "atr": a14,
        "vsma": sma(v, 20), "vol_z": vol_zscore(v, 50),
        "adx": adx_v, "pdi": pdi, "mdi": mdi,
        "macd": m_line, "macd_hist": m_hist, "macd2": m2_line, "macd2_hist": m2_hist,
        "supertrend": supertrend(h, l, c, 10, 3.0),
        "st_fast": supertrend(h, l, c, 7, 2.5), "st_slow": supertrend(h, l, c, 14, 3.5),
        "stoch_k": sk, "stoch_d": sdv,
        "cci": cci(h, l, c, 20), "willr": williams_r(h, l, c, 14),
        "mfi": mfi(h, l, c, v, 14), "aroon_up": ar_up, "aroon_dn": ar_dn,
        "psar": psar(h, l, c), "tenkan": tk, "kijun": kj, "cloud_a": ca, "cloud_b": cb,
        "kelt_mid": kelt_mid, "kelt_up": kelt_up, "kelt_lo": kelt_lo,
        "vwap": vwap_rolling(h, l, c, v, 48), "hull": hull_ma(c, 16), "tema": tema(c, 21),
        "kama": kama(c, 10), "roc": roc, "obv": obv(c, v),
        "linreg_mid": lr_mid, "linreg_slope": lr_slope,
        "swing_hi": shi, "swing_lo": slo, "chandelier": chandelier(h, l, c, 22, 3.0),
    }


# ============================================================ REGIME
def detect_regime(ind, i):
    adx_v = ind["adx"][i]
    e50, a = ind["e50"], ind["atr"]
    price = ind["c"][i]
    if adx_v is None or e50[i] is None or a[i] is None or i < 10 or e50[i - 5] is None:
        return {"name": "UNKNOWN", "direction": None, "strength": 0, "diag": "chưa đủ dữ liệu regime"}
    slope = (e50[i] - e50[i - 5]) / a[i]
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
    return {"name": "TREND_UP" if trend_dir == "long" else "TREND_DOWN",
            "direction": trend_dir, "strength": 35,
            "diag": f"ADX {adx_v:.0f} (trend yếu), EMA50 dốc {slope:+.2f} ATR"}


# ============================================================ cấu trúc
@dataclass
class Signal:
    symbol: str
    direction: str
    entry: float
    sl: float
    tp: float
    atr: float
    rsi: float
    timeframe: str
    ts: float
    by: str = field(default="")
    regime: str = field(default="")
    score: float = field(default=0.0)
    families: str = field(default="")
    fam_scores: dict = field(default_factory=dict)
    atr_pct: float = field(default=0.0)
    funding_rate: float = field(default=0.0)
    vol_factor: float = field(default=1.0)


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
    """Sổ phiếu theo HỌ: (cặp, hướng) -> {family: (candle_ts, sl_mult, tp_mult, score, name)}"""

    def __init__(self, window_sec):
        self.window = window_sec
        self.votes = {}

    def add(self, symbol, direction, family, name, candle_ts, sl_mult, tp_mult, score):
        key = (symbol, direction)
        box = self.votes.setdefault(key, {})
        old = box.get(family)
        if old is None or score >= old[3]:
            box[family] = (candle_ts, sl_mult, tp_mult, score, name)
        stale = [k for k, v in box.items() if candle_ts - v[0] > self.window]
        for k in stale:
            box.pop(k, None)
        return len(box), sorted(v[4] for v in box.values())

    def peek(self, symbol, direction):
        return self.votes.get((symbol, direction), {})

    def consume(self, symbol, direction):
        self.votes.pop((symbol, direction), None)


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


# ============================================================ Scanner
class Scanner:
    def __init__(self, cfg, client):
        self.cfg = cfg
        self.client = client
        self.cache = KlineCache()
        raw = getattr(cfg, "strategies", []) or []
        if raw == ["all"] or "all" in raw:
            self.names = list(LIB.REGISTRY)
        else:
            self.names = []
            for n in raw:
                rn = LIB.resolve(n.strip().lower())
                if rn in LIB.REGISTRY and rn not in self.names:
                    self.names.append(rn)
            if not self.names:
                self.names = list(LIB.REGISTRY)
        self.need = max(1, cfg.min_agree)          # số HỌ đồng thuận tối thiểu
        self.single_strong = getattr(cfg, "single_strong", 82.0)
        self.book = ConsensusBook(cfg.confirm_window_min * 60)
        self._done = {}
        self._lock = threading.Lock()
        # v5: sổ bóng + tay ngược xu hướng bóng (chỉ ghi, không vào lệnh thật)
        self.shadow = None
        self.counter_shadow = None
        self._shadow_last_ts = {}
        self._funding_cache = {}
        if getattr(cfg, "shadow_enabled", True):
            try:
                from shadow import ShadowBook
                self.shadow = ShadowBook(cfg=cfg, slot_mode=getattr(cfg, "shadow_slot_mode", "band"))
            except Exception:
                self.shadow = None
        if getattr(cfg, "counter_shadow_enabled", True):
            try:
                from counter_shadow import CounterShadow
                self.counter_shadow = CounterShadow(cfg=cfg)
            except Exception:
                self.counter_shadow = None
            try:
                from elite_shadow import EliteShadow
                self.elite_shadow = EliteShadow(cfg=cfg)
            except Exception:
                self.elite_shadow = None
            self._candle_last_ts = {}

    def funding_of(self, symbol):
        """Funding hiện tại (cache 5 phút). Trả (rate, phút_tới_giờ_funding) hoặc (None, None)."""
        now = time.time()
        hit = self._funding_cache.get(symbol)
        if hit and now - hit[0] < 300:
            return hit[1], hit[2]
        rate, mins = None, None
        try:
            f = self.client.get_funding_rate(symbol)
            if f:
                rate = f["funding_rate"]
                if f["next_settle_ms"]:
                    mins = max(0.0, (f["next_settle_ms"] / 1000 - now) / 60)
        except Exception:
            pass
        self._funding_cache[symbol] = (now, rate, mins)
        return rate, mins

    def funding_block(self, symbol, direction):
        """(chặn?, lý do) — chỉ chặn khi FUNDING_GUARD=block, funding cực đoan ngược
        hướng lệnh (lệnh phải TRẢ funding) và sắp tới giờ funding."""
        if getattr(self.cfg, "funding_guard", "warn") != "block":
            return False, ""
        rate, mins = self.funding_of(symbol)
        if rate is None or mins is None:
            return False, ""
        pays = (direction == "long" and rate > 0) or (direction == "short" and rate < 0)
        if pays and abs(rate) >= getattr(self.cfg, "funding_extreme", 0.0005) \
                and mins <= getattr(self.cfg, "funding_window_min", 30.0):
            return True, f"funding {rate * 100:.3f}% ngược lệnh, còn {mins:.0f} phút tới giờ funding"
        return False, ""

    def get_klines(self, symbol, use_cache=True):
        if use_cache:
            cached = self.cache.get(symbol, self.cfg.timeframe)
            if cached:
                return cached
        kl = self.client.get_klines(symbol, self.cfg.timeframe, limit=400)
        self.cache.put(symbol, self.cfg.timeframe, kl)
        return kl

    def _prepare(self, symbol):
        try:
            kl = self.get_klines(symbol, use_cache=True)
            times = [int(t) for t in kl["time"]][:-1]
            o = [float(x) for x in kl["open"]][:-1]
            c = [float(x) for x in kl["close"]][:-1]
            h = [float(x) for x in kl["high"]][:-1]
            l = [float(x) for x in kl["low"]][:-1]
            v = [float(x) for x in kl["vol"]][:-1]
        except Exception:
            return None
        if len(c) < 120:
            return None
        closed_ts = times[-1]
        ind = build_indicators(o, h, l, c, v)
        i = len(c) - 1
        regime = detect_regime(ind, i)
        ctx = {"o": o, "c": c, "h": h, "l": l, "v": v, "times": times, "i": i,
               "symbol": symbol, "ind": ind, "client": self.client,
               "cfg": self.cfg, "regime": regime}
        return ctx, closed_ts

    def evaluate(self, ctx):
        """Chạy mọi chiến lược được bật + đúng regime -> list (name, family, dir, sl_m, tp_m, diag, score)."""
        out = []
        rg_name = ctx["regime"]["name"]
        for name in self.names:
            meta = LIB.REGISTRY[name]
            if rg_name not in meta["regimes"]:
                out.append((name, meta["family"], None, None, None, f"regime {rg_name} không thuộc họ này", 0))
                continue
            try:
                direction, sl_m, tp_m, diag, score = meta["fn"](ctx)
            except Exception as e:  # noqa: BLE001
                out.append((name, meta["family"], None, None, None, f"lỗi: {e}", 0))
                continue
            out.append((name, meta["family"], direction, sl_m, tp_m, diag, score))
        return out

    # ---------------------------------------------------- đa khung v4
    def _mtf_data(self, symbol):
        """Lấy M1 (gộp M3/M5) + M15/M60/H4 trực tiếp từ API."""
        import mtf
        try:
            kl1 = self.client.get_klines(symbol, "Min1", limit=1500)
            t1 = [int(t) for t in kl1["time"]][:-1]
            c1 = [(float(kl1["open"][j]), float(kl1["high"][j]), float(kl1["low"][j]),
                   float(kl1["close"][j]), float(kl1["vol"][j])) for j in range(len(t1))]
            data = {}
            for tf in mtf.EXEC_TFS:
                tt, cc = (t1, c1) if tf == "Min1" else mtf.aggregate(t1, c1, mtf.TF_MIN[tf])
                if len(cc) < 120:
                    return None
                data[tf] = mtf.tf_ctx(tt, cc, self.cfg, self.client, symbol)
            for tf, _w in mtf.BIAS_TFS:
                kl = self.client.get_klines(symbol, tf, limit=300)
                tt = [int(t) for t in kl["time"]][:-1]
                cc = [(float(kl["open"][j]), float(kl["high"][j]), float(kl["low"][j]),
                       float(kl["close"][j]), float(kl["vol"][j])) for j in range(len(tt))]
                if len(cc) < 80:
                    return None
                data[tf] = mtf.tf_ctx(tt, cc, self.cfg, self.client, symbol)
            return data
        except Exception:
            return None

    def score_of(self, symbol):
        """Tính điểm vào lệnh hiện tại (cả 2 hướng) + bias + regime từng khung."""
        import mtf
        data = self._mtf_data(symbol)
        if not data:
            return None
        now_ts = data["Min1"]["times"][-1]
        fired_by_tf = {}
        regimes = {}
        for tf in mtf.EXEC_TFS:
            ctx = data[tf]
            i = len(ctx["c"]) - 1
            fired, regime = mtf.evaluate_tf(ctx, i, self.names)
            regimes[tf] = regime
            age_min = (now_ts - ctx["times"][i]) / 60
            fired_by_tf[tf] = fired if age_min <= mtf.SIGNAL_TTL_MIN[tf] + mtf.TF_MIN[tf] else []
        bias_regimes = {}
        for tf, _w in mtf.BIAS_TFS:
            ctx = data[tf]
            bias_regimes[tf] = mtf.regime_at(ctx, len(ctx["c"]) - 1)
        bias, parts = mtf.bias_from_regimes(bias_regimes)
        scored = mtf.score_direction(fired_by_tf, bias, regimes.get("Min5"))
        # Họ chiến lược khung lớn (M15/M60) đang đồng hướng — dùng cho HTF_CONFIRM=family
        htf_fams = {"long": set(), "short": set()}
        for tf in ("Min15", "Min60"):
            ctx = data[tf]
            fired, _rg = mtf.evaluate_tf(ctx, len(ctx["c"]) - 1, self.names)
            for _n, fam, d, _s, _t, _sc in fired:
                htf_fams[d].add(fam)
        m5 = data["Min5"]
        m1 = data["Min1"]
        # vol_factor: ATR% M60 hiện tại so với trung vị dài hơn (kẹp 0.5–1.25)
        vol_factor = 1.0
        try:
            m60 = data["Min60"]
            atrs = [a / c for a, c in zip(m60["ind"]["atr"], m60["c"]) if a and c]
            if len(atrs) >= 50:
                srt = sorted(atrs)
                med = srt[len(srt) // 2]
                if atrs[-1] > 0:
                    vol_factor = min(1.25, max(0.5, med / atrs[-1]))
        except Exception:
            vol_factor = 1.0
        return {"symbol": symbol, "price": data["Min1"]["c"][-1], "bias": bias,
                "bias_parts": parts, "bias_regimes": bias_regimes, "exec_regimes": regimes,
                "scored": scored, "atr_m5": m5["ind"]["atr"][-1],
                "m60_dir": bias_regimes["Min60"].get("direction"),
                "htf_fams": {d: sorted(v) for d, v in htf_fams.items()},
                "rsi": data["Min5"]["ind"]["rsi"][-1],
                "ts": int(m1["times"][-1]),
                "m1_last": (m1["o"][-1], m1["h"][-1], m1["l"][-1], m1["c"][-1]),
                "m1_ctx": m1, "m3_ctx": data.get("Min3"), "m5_ctx": m5,
                "m60_ctx": data.get("Min60"), "vol_factor": round(vol_factor, 3)}

    def _record_candle(self, sym, ts, o, h, l, c):
        """Ghi nến M1 vĩnh viễn vào candles/{sym}_m1.jsonl (v5.1).

        MEXC chỉ giữ ~31 ngày M1; tự ghi từ hôm nay thì sau 2–3 tháng tool có
        dữ liệu M1 dài hạn của riêng mình để walk-forward thật. Chống trùng
        theo ts (restart không ghi lại nến cũ đã có trong file).
        """
        if not getattr(self.cfg, "candle_record", True):
            return
        import json as _json
        import time as _time
        month = _time.strftime("%Y-%m", _time.gmtime(int(ts)))
        fname = f"{sym}_m1_{month}.jsonl"
        key = (sym, month)
        last = self._candle_last_ts.get(key)
        if last is None:
            last = -1
            try:
                path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "candles", fname)
                if os.path.exists(path):
                    with open(path, "rb") as f:
                        f.seek(0, 2)
                        size = f.tell()
                        f.seek(max(0, size - 4096))
                        tail = f.read().decode("utf-8", "ignore").strip().splitlines()
                    if tail:
                        last = int(_json.loads(tail[-1])[0])
            except Exception:
                last = -1
            self._candle_last_ts[key] = last
        if int(ts) <= last:
            return
        try:
            d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "candles")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, fname), "a", encoding="utf-8") as f:
                f.write(_json.dumps([int(ts), o, h, l, c]) + "\n")
            self._candle_last_ts[key] = int(ts)
        except Exception:
            pass

    def _shadow_feed(self, sym, info):
        """Nạp nến M1 mới vào sổ bóng + ghi tín hiệu ≥60 (band slots) + tay ngược bóng."""
        try:
            ts = info.get("ts")
            if ts and self._shadow_last_ts.get(sym) != ts:
                self._shadow_last_ts[sym] = ts
                o, h, l, c = info["m1_last"]
                self._record_candle(sym, ts, o, h, l, c)
                if self.shadow:
                    self.shadow.on_candle(sym, ts, o, h, l, c)
                if self.counter_shadow:
                    self.counter_shadow.on_candle(sym, ts, o, h, l, c)
                if self.elite_shadow:
                    self.elite_shadow.on_candle(sym, ts, o, h, l, c)
                    self.elite_shadow.evaluate(sym, info.get("m60_ctx"), ts)
            if self.shadow and info.get("scored"):
                for direction, sd in info["scored"].items():
                    self.shadow.observe(
                        sym, direction, sd, signal_ts=ts, atr_m5=info.get("atr_m5"),
                        bias=info.get("bias"), m60_dir=info.get("m60_dir"),
                        regime=info["exec_regimes"]["Min5"]["name"])
            if self.counter_shadow:
                self.counter_shadow.evaluate(sym, info)
        except Exception:
            pass  # lớp bóng không bao giờ được làm hỏng vòng quét thật

    def scan_mtf(self, watchlist):
        import mtf
        events = []
        for sym in watchlist:
            info = self.score_of(sym)
            if not info:
                continue
            self._shadow_feed(sym, info)
            if not info["scored"]:
                continue
            for direction, sd in info["scored"].items():
                events.append(("score", sym, direction, sd["score"], self.cfg.score_threshold))
                entry = info["price"]
                atr_v = info["atr_m5"]
                if not atr_v:
                    continue
                sl, tp = _levels(self.client, sym, direction, entry, atr_v,
                                 sd["sl_mult"] * getattr(self.cfg, "sl_scale", 1.0),
                                 sd["tp_mult"] * getattr(self.cfg, "tp_scale", 1.0),
                                 self.cfg.min_rr)
                if sl is None:
                    continue
                ok, _why = mtf.entry_ok(sd, self.cfg, entry, sl, direction=direction,
                                        m60_dir=info.get("m60_dir"), htf_fams=info.get("htf_fams"))
                if not ok:
                    continue
                blocked, _fb = self.funding_block(sym, direction)
                if blocked:
                    continue
                if time.gmtime().tm_hour in getattr(self.cfg, "block_hours_utc", set()):
                    continue
                with self._lock:
                    key = (sym, direction, int(time.time() // 60))
                    if self._done.get(key):
                        continue
                    self._done[key] = True
                _fr, _fm = self.funding_of(sym)
                sig = Signal(symbol=sym, direction=direction, entry=entry, sl=sl, tp=tp,
                             atr=atr_v, rsi=info["rsi"] or 50.0, timeframe="M1/M3/M5",
                             ts=time.time(), by="+".join(sd["names"][:6]),
                             regime=info["exec_regimes"]["Min5"]["name"],
                             score=sd["score"], families="+".join(sd["families"]),
                             fam_scores=sd.get("fam_scores", {}),
                             atr_pct=(atr_v / entry if entry else 0.0),
                             funding_rate=(_fr or 0.0),
                             vol_factor=info.get("vol_factor", 1.0))
                events.append(("signal", sig))
        return events

    def scan(self, watchlist):
        if getattr(self.cfg, "mtf_mode", False):
            return self.scan_mtf(watchlist)
        events = []
        for sym in watchlist:
            prep = self._prepare(sym)
            if not prep:
                continue
            ctx, closed_ts = prep
            if ctx["regime"]["name"] in ("VOLATILE", "UNKNOWN"):
                continue
            fired = []
            for name, family, direction, sl_m, tp_m, _diag, score in self.evaluate(ctx):
                with self._lock:
                    if self._done.get((sym, name)) == closed_ts:
                        continue
                    self._done[(sym, name)] = closed_ts
                if direction:
                    fired.append((name, family, direction, sl_m, tp_m, score))
            for name, family, direction, sl_m, tp_m, score in fired:
                agree, names = self.book.add(sym, direction, family, name, closed_ts, sl_m, tp_m, score)
                events.append(("vote", sym, direction, name, agree, self.need))
                strong_single = score >= self.single_strong and ctx["regime"]["strength"] >= 50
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
                      by="+".join(names), regime=ctx["regime"]["name"], score=score,
                      families="+".join(sorted(votes)))

    def report(self, symbol):
        prep = self._prepare(symbol)
        if not prep:
            return None
        ctx, _ = prep
        rows = []
        for name, family, direction, _s, _t, diag, score in self.evaluate(ctx):
            if direction:
                rows.append((name, direction, f"[{family}] {diag} | điểm {score:.0f}"))
        rg = ctx["regime"]
        rows.insert(0, ("regime", rg["direction"],
                        f"{rg['name']} (mạnh {rg['strength']}/100) — {rg['diag']}"))
        return rows

    def regime_of(self, symbol):
        prep = self._prepare(symbol)
        if not prep:
            return None
        ctx, _ = prep
        fired = [(n, d, s) for n, f, d, _a, _b, _dg, s in self.evaluate(ctx) if d]
        return {"symbol": symbol, "regime": ctx["regime"],
                "price": ctx["c"][ctx["i"]],
                "rsi": ctx["ind"]["rsi"][ctx["i"]],
                "atr": ctx["ind"]["atr"][ctx["i"]],
                "signals": fired}
