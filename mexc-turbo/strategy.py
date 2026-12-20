# -*- coding: utf-8 -*-
"""
Chiến lược giao dịch của MEXC TURBO — HỆ ĐA CHIẾN LƯỢC + ĐỒNG THUẬN

3 chiến lược chạy song song trên cùng bộ nến (chỉ xét nến ĐÃ ĐÓNG — không repaint):

  1. ema       : EMA(9) cắt EMA(21) + lọc xu hướng EMA(50) + RSI + volume   (bám xu hướng)
  2. breakout  : đóng nến vượt biên Donchian(20) + volume mạnh              (bùng nổ)
  3. meanrev   : RSI cực trị chạm BB(20,2) khi ADX≤25 (đi ngang)            (lội ngược dòng)

VÀO LỆNH CHỈ KHI ≥ MIN_AGREE chiến lược cùng báo CÙNG HƯỚNG trên cùng cặp
trong CONFIRM_WINDOW_MIN phút — bỏ tín hiệu "đơn độc" hay sai chế độ thị trường.

SL/TP: tính từ ATR(14), luôn ép tỉ lệ RR ≥ MIN_RR.
"""
import threading
import time
from dataclasses import dataclass, field


# ============================================================ chỉ báo
def ema(vals, n):
    if not vals or len(vals) < n:
        return []
    k = 2.0 / (n + 1)
    out = [sum(vals[:n]) / n]
    for v in vals[n:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def rsi(vals, n=14):
    if len(vals) < n + 1:
        return []
    gains, losses = [], []
    for i in range(1, len(vals)):
        d = vals[i] - vals[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[:n]) / n
    al = sum(losses[:n]) / n
    out = [100.0 if al == 0 else 100 - 100 / (1 + ag / al)]
    for i in range(n, len(gains)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
        out.append(100.0 if al == 0 else 100 - 100 / (1 + ag / al))
    return out


def atr(highs, lows, closes, n=14):
    if len(closes) < n + 1:
        return []
    trs = []
    for i in range(1, len(closes)):
        trs.append(max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        ))
    out = [sum(trs[:n]) / n]
    for i in range(n, len(trs)):
        out.append((out[-1] * (n - 1) + trs[i]) / n)
    return out


def sma(vals, n):
    if len(vals) < n:
        return []
    return [sum(vals[i:i + n]) / n for i in range(len(vals) - n + 1)]


def stdev(vals, n):
    if len(vals) < n:
        return []
    out = []
    for i in range(n - 1, len(vals)):
        w = vals[i - n + 1:i + 1]
        m = sum(w) / n
        out.append((sum((x - m) ** 2 for x in w) / n) ** 0.5)
    return out


def adx(highs, lows, closes, n=14):
    """ADX(14) kiểu Wilder — dùng để phân biệt thị trường TREND vs ĐI NGANG."""
    if len(closes) < 2 * n + 2:
        return []
    pdm, mdm, trs = [], [], []
    for i in range(1, len(closes)):
        up = highs[i] - highs[i - 1]
        dn = lows[i - 1] - lows[i]
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
        trs.append(max(highs[i] - lows[i],
                       abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    str_ = [sum(trs[:n])]
    spdm = [sum(pdm[:n])]
    smdm = [sum(mdm[:n])]
    for i in range(n, len(trs)):
        str_.append(str_[-1] - str_[-1] / n + trs[i])
        spdm.append(spdm[-1] - spdm[-1] / n + pdm[i])
        smdm.append(smdm[-1] - smdm[-1] / n + mdm[i])
    dxs = []
    for i in range(len(str_)):
        if str_[i] <= 0:
            dxs.append(0.0)
            continue
        pdi = 100 * spdm[i] / str_[i]
        mdi = 100 * smdm[i] / str_[i]
        s = pdi + mdi
        dxs.append(100 * abs(pdi - mdi) / s if s else 0.0)
    if len(dxs) < n:
        return []
    out = [sum(dxs[:n]) / n]
    for i in range(n, len(dxs)):
        out.append((out[-1] * (n - 1) + dxs[i]) / n)
    return out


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
    by: str = field(default="")   # "ema+breakout" — chiến lược đồng thuận


class KlineCache:
    """Cache nến chung: quét vừa lấy, hotkey vào lệnh lấy ngay (nhanh)."""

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
    """Sổ phiếu: mỗi chiến lược bỏ phiếu 1 lần/nến cho (cặp, hướng)."""

    def __init__(self, window_sec):
        self.window = window_sec
        self.votes = {}   # (symbol, dir) -> {name: (candle_ts, sl, tp)}

    def add(self, symbol, direction, name, candle_ts, sl, tp):
        key = (symbol, direction)
        box = self.votes.setdefault(key, {})
        box[name] = (candle_ts, sl, tp)
        # bỏ phiếu quá hạn
        stale = [k for k, v in box.items() if candle_ts - v[0] > self.window]
        for k in stale:
            box.pop(k, None)
        return len(box), sorted(box)

    def peek(self, symbol, direction):
        return self.votes.get((symbol, direction), {})

    def consume(self, symbol, direction):
        self.votes.pop((symbol, direction), None)


# ============================================================ SL/TP chung
def _round_levels(client, symbol, direction, entry, sl_dist, tp_dist, min_rr):
    try:
        if direction == "long":
            sl = client.round_price(symbol, entry - sl_dist)
            tp = client.round_price(symbol, entry + tp_dist)
        else:
            sl = client.round_price(symbol, entry + sl_dist)
            tp = client.round_price(symbol, entry - tp_dist)
    except Exception:
        return None, None
    risk = abs(entry - sl)
    if risk <= 0:
        return None, None
    if abs(tp - entry) / risk < min_rr:
        # nới TP đạt tối thiểu RR (trước khi làm tròn)
        if direction == "long":
            tp = client.round_price(symbol, entry + min_rr * risk)
        else:
            tp = client.round_price(symbol, entry - min_rr * risk)
        if abs(tp - entry) / risk < min_rr:
            return None, None
    return sl, tp


# ============================================================ 3 chiến lược
def _sig_ema(ctx):
    """EMA9/21 cross theo xu hướng EMA50 + RSI + volume."""
    c, ind, i, sym = ctx["c"], ctx["ind"], ctx["i"], ctx["symbol"]
    e9, e21, e50 = ind["e9"], ind["e21"], ind["e50"]
    r, a, vs = ind["rsi"], ind["atr"], ind["vsma"]
    if not (e9 and e21 and e50 and r and a and vs):
        return None, None, None, "thiếu dữ liệu nến"
    i9, i21, i50 = i - 8, i - 20, i - 49
    if min(i9, i21, i50) < 1:
        return None, None, None, "chưa đủ nến (cần ≥60)"
    price, atr_v, rsi_v = c[i], a[-1], r[-1]
    vol_ok = ctx["v"][i] >= 0.8 * vs[-1]
    cross_up = e9[i9 - 1] <= e21[i21 - 1] and e9[i9] > e21[i21]
    cross_dn = e9[i9 - 1] >= e21[i21 - 1] and e9[i9] < e21[i21]
    diag = f"RSI {rsi_v:.0f}, e9/e21 {'>' if e9[i9] > e21[i21] else '<'}, vol {'ok' if vol_ok else 'yếu'}"
    if cross_up and price > e50[i50] and vol_ok and 48 <= rsi_v <= 72:
        sl, tp = _round_levels(ctx["client"], sym, "long", price,
                               ctx["cfg"].sl_atr * atr_v, ctx["cfg"].tp_atr * atr_v,
                               ctx["cfg"].min_rr)
        if sl:
            return "long", sl, tp, diag
    if cross_dn and price < e50[i50] and vol_ok and 28 <= rsi_v <= 52:
        sl, tp = _round_levels(ctx["client"], sym, "short", price,
                               ctx["cfg"].sl_atr * atr_v, ctx["cfg"].tp_atr * atr_v,
                               ctx["cfg"].min_rr)
        if sl:
            return "short", sl, tp, diag
    return None, None, None, diag


def _sig_breakout(ctx):
    """Đóng nến vượt biên Donchian(20) trước đó + volume ≥ trung bình 20."""
    c, h, l, v, i = ctx["c"], ctx["h"], ctx["l"], ctx["v"], ctx["i"]
    ind, sym = ctx["ind"], ctx["symbol"]
    a, vs = ind["atr"], ind["vsma"]
    if i < 21 or not a or not vs:
        return None, None, None, "chưa đủ nến (cần ≥22)"
    price, atr_v = c[i], a[-1]
    don_hi = max(h[i - 20:i])
    don_lo = min(l[i - 20:i])
    vol_ok = v[i] >= 1.0 * vs[-1]
    diag = f"đóng {price:.4g} | Donchian20 {don_lo:.4g}–{don_hi:.4g} | vol {'ok' if vol_ok else 'yếu'}"
    if vol_ok and price > don_hi:
        sl, tp = _round_levels(ctx["client"], sym, "long", price,
                               ctx["cfg"].sl_atr * atr_v, 2.5 * atr_v, ctx["cfg"].min_rr)
        if sl:
            return "long", sl, tp, diag
    if vol_ok and price < don_lo:
        sl, tp = _round_levels(ctx["client"], sym, "short", price,
                               ctx["cfg"].sl_atr * atr_v, 2.5 * atr_v, ctx["cfg"].min_rr)
        if sl:
            return "short", sl, tp, diag
    return None, None, None, diag


def _sig_meanrev(ctx):
    """RSI cực trị + đóng nến ngoài dải Bollinger khi thị trường ĐI NGANG (ADX≤25)."""
    c, i, sym = ctx["c"], ctx["i"], ctx["symbol"]
    ind = ctx["ind"]
    r, a, sma20, sd, adx_v = ind["rsi"], ind["atr"], ind["sma20"], ind["sd20"], ind["adx"]
    if not (r and a and sma20 and sd):
        return None, None, None, "chưa đủ nến (cần ≥40)"
    price, atr_v, rsi_v = c[i], a[-1], r[-1]
    adx_last = adx_v[-1] if adx_v else None
    ranging = adx_last is None or adx_last <= 25
    mid = sma20[-1]
    upper = mid + 2 * sd[-1]
    lower = mid - 2 * sd[-1]
    diag = (f"RSI {rsi_v:.0f}, BB {lower:.4g}/{upper:.4g}, "
            f"ADX {'?' if adx_last is None else f'{adx_last:.0f}'}"
            f"{' (đi ngang ✓)' if ranging else ' (đang trend — bỏ)'}")
    if not ranging:
        return None, None, None, diag
    if price < lower and rsi_v <= 30:
        sl_dist = 1.2 * atr_v
        tp_dist = max(mid - price, ctx["cfg"].min_rr * sl_dist)  # target giữa dải
        sl, tp = _round_levels(ctx["client"], sym, "long", price, sl_dist, tp_dist,
                               ctx["cfg"].min_rr)
        if sl:
            return "long", sl, tp, diag
    if price > upper and rsi_v >= 70:
        sl_dist = 1.2 * atr_v
        tp_dist = max(price - mid, ctx["cfg"].min_rr * sl_dist)
        sl, tp = _round_levels(ctx["client"], sym, "short", price, sl_dist, tp_dist,
                               ctx["cfg"].min_rr)
        if sl:
            return "short", sl, tp, diag
    return None, None, None, diag


IMPLS = {
    "ema": _sig_ema,
    "breakout": _sig_breakout,
    "meanrev": _sig_meanrev,
}


# ============================================================ Scanner
class Scanner:
    def __init__(self, cfg, client):
        self.cfg = cfg
        self.client = client
        self.cache = KlineCache()
        self.need = max(1, min(cfg.min_agree, len(cfg.strategies)))
        self.book = ConsensusBook(cfg.confirm_window_min * 60)
        self._done = {}          # (symbol, name) -> closed_ts (chống vote trùng nến)
        self._lock = threading.Lock()

    # ----- nến -----
    def get_klines(self, symbol, use_cache=True):
        if use_cache:
            cached = self.cache.get(symbol, self.cfg.timeframe)
            if cached:
                return cached
        kl = self.client.get_klines(symbol, self.cfg.timeframe, limit=200)
        self.cache.put(symbol, self.cfg.timeframe, kl)
        return kl

    def _prepare(self, symbol):
        try:
            kl = self.get_klines(symbol, use_cache=True)
            times = [int(t) for t in kl["time"]]
            c = [float(x) for x in kl["close"]][:-1]     # bỏ nến đang hình thành
            h = [float(x) for x in kl["high"]][:-1]
            l = [float(x) for x in kl["low"]][:-1]
            v = [float(x) for x in kl["vol"]][:-1]
        except Exception:
            return None
        if len(c) < 60:
            return None
        closed_ts = times[-2]
        ind = {
            "e9": ema(c, 9), "e21": ema(c, 21), "e50": ema(c, 50),
            "rsi": rsi(c, 14), "atr": atr(h, l, c, 14),
            "vsma": sma(v, 20), "sma20": sma(c, 20), "sd20": stdev(c, 20),
            "adx": adx(h, l, c, 14),
        }
        ctx = {
            "c": c, "h": h, "l": l, "v": v, "i": len(c) - 1,
            "symbol": symbol, "ind": ind, "client": self.client, "cfg": self.cfg,
        }
        return ctx, closed_ts

    # ----- quét: trả về sự kiện [('vote',...), ('signal', Signal)] -----
    def scan(self, watchlist):
        events = []
        for sym in watchlist:
            prep = self._prepare(sym)
            if not prep:
                continue
            ctx, closed_ts = prep
            fired = []
            for name in self.cfg.strategies:
                with self._lock:
                    if self._done.get((sym, name)) == closed_ts:
                        continue      # đã xét chiến lược này trên nến này
                    self._done[(sym, name)] = closed_ts
                try:
                    direction, sl, tp, _diag = IMPLS[name](ctx)
                except Exception:
                    continue
                if direction:
                    fired.append((name, direction, sl, tp))

            for name, direction, sl, tp in fired:
                agree, names = self.book.add(sym, direction, name, closed_ts, sl, tp)
                events.append(("vote", sym, direction, name, agree, self.need))
                if agree >= self.need:
                    sig = self._consensus_signal(ctx, closed_ts, direction, names)
                    self.book.consume(sym, direction)
                    if sig:
                        events.append(("signal", sig))
        return events

    def _consensus_signal(self, ctx, closed_ts, direction, names):
        votes = self.book.peek(ctx["symbol"], direction)
        entry = ctx["c"][ctx["i"]]
        # chọn SL BẢO THỦ nhất (khoảng cách lớn nhất) trong các phiếu đồng thuận
        best_sl = best_tp = None
        best_dist = -1.0
        for _name, (_ts, sl, tp) in votes.items():
            if sl is None:
                continue
            d = abs(entry - sl)
            if d > best_dist:
                best_dist, best_sl, best_tp = d, sl, tp
        if best_sl is None:
            return None
        ind = ctx["ind"]
        atr_v = ind["atr"][-1] if ind["atr"] else abs(entry - best_sl)
        rsi_v = ind["rsi"][-1] if ind["rsi"] else 50.0
        return Signal(
            symbol=ctx["symbol"], direction=direction, entry=entry,
            sl=best_sl, tp=best_tp, atr=atr_v, rsi=rsi_v,
            timeframe=self.cfg.timeframe, ts=time.time(),
            by="+".join(names),
        )

    # ----- báo cáo cho --check: chạy mọi chiến lược, không đụng sổ phiếu -----
    def report(self, symbol):
        prep = self._prepare(symbol)
        if not prep:
            return None
        ctx, _ = prep
        rows = []
        for name in self.cfg.strategies:
            try:
                direction, _sl, _tp, diag = IMPLS[name](ctx)
            except Exception as e:  # noqa: BLE001
                rows.append((name, None, f"lỗi: {e}"))
                continue
            rows.append((name, direction, diag))
        return rows
