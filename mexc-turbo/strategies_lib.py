# -*- coding: utf-8 -*-
"""
Thư viện 100 chiến lược của MEXC TURBO v3 — tổ chức theo HỌ (family) và REGIME.

Họ chiến lược (theo taxonomy hệ thống hóa từ nghiên cứu trend-following /
breakout / momentum / mean-reversion / session / liquidity-sweep / event-driven):

  trend      : bám xu hướng (EMA cross, Hull, TEMA, golden cross...)
  momentum   : động lượng (MACD, Supertrend, ADX/DI, Aroon, PSAR, ROC...)
  breakout   : phá vỡ (Donchian/Turtle, Keltner, Bollinger, squeeze, NR7, ORB...)
  pullback   : hồi rồi tiếp diễn (EMA pullback, Fibonacci, cờ, VWAP...)
  structure  : cấu trúc giá (Ichimoku, BOS, quét thanh khoản, order block...)
  meanrev    : hồi quy trung bình khi đi ngang (RSI, Stochastic, CCI, VWAP...)
  news       : đánh tin/sự kiện qua "nến tin" (biên độ + volume bất thường)
  divergence : phân kỳ RSI/MACD/OBV
  pattern    : mẫu nến (engulfing, hammer, marubozu, tweezer...)
  stat       : thống kê (z-score, kênh hồi quy, slope...)
  session    : theo phiên (Á/Âu/Mỹ)
  composite  : tổng hợp nhiều chỉ báo / chuyển đổi theo regime

Mỗi chiến lược trả về (direction, sl_mult, tp_mult, diag, score).
sl_mult/tp_mult là hệ số × ATR(14). Scanner chỉ cho chiến lược bắn trong
regime thuộc danh sách `regimes` của nó; đồng thuận tính theo HỌ để tránh
nhiều biến thể tương quan của cùng một ý tưởng tự "đồng thuận" với nhau.
"""
import datetime


def _t(ctx, d):
    rg = ctx["regime"]
    return rg["direction"] == d and rg["name"] in ("TREND_UP", "TREND_DOWN")


def _r(ctx):
    return ctx["regime"]["name"] == "RANGE"


def _nv(ctx):
    return ctx["regime"]["name"] != "VOLATILE"


def _v(ctx, i, key):
    return ctx["ind"][key][i]


def _vol_ratio(ctx, i):
    vs = ctx["ind"]["vsma"][i]
    return ctx["v"][i] / vs if vs else 0.0


REGISTRY = {}


def reg(name, family, regimes, desc):
    def deco(fn):
        REGISTRY[name] = {"family": family, "regimes": set(regimes), "desc": desc, "fn": fn}
        return fn
    return deco


TREND = ("TREND_UP", "TREND_DOWN")
RANGE = ("RANGE",)
ALLR = ("TREND_UP", "TREND_DOWN", "RANGE")


# ============================================================ TREND (10)
def _ema_cross(fast, slow, use_rsi=True):
    def fn(ctx):
        i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
        ef, es = ind[f"e{fast}"], ind[f"e{slow}"]
        if None in (ef[i], es[i], ef[i - 1], es[i - 1]) or i < 1:
            return None, None, None, "thiếu dữ liệu", 0
        up = ef[i - 1] <= es[i - 1] and ef[i] > es[i]
        dn = ef[i - 1] >= es[i - 1] and ef[i] < es[i]
        diag = f"EMA{fast}{'>' if ef[i] > es[i] else '<'}EMA{slow}"
        rsi_v = ind["rsi"][i] or 50
        if up and _t(ctx, "long") and (not use_rsi or 45 <= rsi_v <= 75):
            return "long", 1.5, 2.6, diag, 64
        if dn and _t(ctx, "short") and (not use_rsi or 25 <= rsi_v <= 55):
            return "short", 1.5, 2.6, diag, 64
        return None, None, None, diag, 0
    return fn


for _f, _s in [(5, 13), (8, 21), (9, 21), (12, 26), (20, 50), (50, 200)]:
    reg(f"ema_{_f}_{_s}", "trend", TREND, f"EMA{_f} cắt EMA{_s} theo xu hướng")(_ema_cross(_f, _s))


@reg("ema_ribbon", "trend", TREND, "Dải EMA 5>13>21>50 xếp hàng + giá hồi chạm EMA13 rồi bật")
def _ribbon(ctx):
    i, ind, c, l, h = ctx["i"], ctx["ind"], ctx["c"], ctx["l"], ctx["h"]
    e5, e13, e21, e50, a = ind["e5"], ind["e13"], ind["e21"], ind["e50"], ind["atr"]
    if None in (e5[i], e13[i], e21[i], e50[i], a[i]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"ribbon {'tăng' if e5[i] > e13[i] > e21[i] > e50[i] else 'giảm' if e5[i] < e13[i] < e21[i] < e50[i] else 'rối'}"
    if e5[i] > e13[i] > e21[i] > e50[i] and l[i] <= e13[i] + 0.3 * a[i] and c[i] > e5[i] and _t(ctx, "long"):
        return "long", 1.3, 2.8, diag, 74
    if e5[i] < e13[i] < e21[i] < e50[i] and h[i] >= e13[i] - 0.3 * a[i] and c[i] < e5[i] and _t(ctx, "short"):
        return "short", 1.3, 2.8, diag, 74
    return None, None, None, diag, 0


@reg("hull_cross", "trend", TREND, "Hull MA(16) cắt EMA21")
def _hull(ctx):
    i, ind = ctx["i"], ctx["ind"]
    hu, e21 = ind["hull"], ind["e21"]
    if None in (hu[i], e21[i], hu[i - 1], e21[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"Hull{'>' if hu[i] > e21[i] else '<'}EMA21"
    if hu[i - 1] <= e21[i - 1] and hu[i] > e21[i] and _t(ctx, "long"):
        return "long", 1.4, 2.6, diag, 66
    if hu[i - 1] >= e21[i - 1] and hu[i] < e21[i] and _t(ctx, "short"):
        return "short", 1.4, 2.6, diag, 66
    return None, None, None, diag, 0


@reg("tema_cross", "trend", TREND, "TEMA(21) cắt EMA50")
def _tema(ctx):
    i, ind = ctx["i"], ctx["ind"]
    te, e50 = ind["tema"], ind["e50"]
    if None in (te[i], e50[i], te[i - 1], e50[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"TEMA{'>' if te[i] > e50[i] else '<'}EMA50"
    if te[i - 1] <= e50[i - 1] and te[i] > e50[i] and _t(ctx, "long"):
        return "long", 1.5, 2.8, diag, 66
    if te[i - 1] >= e50[i - 1] and te[i] < e50[i] and _t(ctx, "short"):
        return "short", 1.5, 2.8, diag, 66
    return None, None, None, diag, 0


@reg("golden_cross", "trend", TREND, "SMA50 cắt SMA200 (golden/death cross)")
def _golden(ctx):
    i, ind = ctx["i"], ctx["ind"]
    s50, s200 = ind["sma50"], ind["sma200"]
    if None in (s50[i], s200[i], s50[i - 1], s200[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"SMA50{'>' if s50[i] > s200[i] else '<'}SMA200"
    if s50[i - 1] <= s200[i - 1] and s50[i] > s200[i]:
        return "long", 2.0, 4.0, diag, 72
    if s50[i - 1] >= s200[i - 1] and s50[i] < s200[i]:
        return "short", 2.0, 4.0, diag, 72
    return None, None, None, diag, 0


# ============================================================ MOMENTUM (12)
def _macd_flip(line_key, hist_key, sl=1.4, tp=2.8):
    def fn(ctx):
        i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
        line, hist, e50 = ind[line_key], ind[hist_key], ind["e50"]
        if None in (line[i], hist[i], hist[i - 1], e50[i]):
            return None, None, None, "thiếu dữ liệu", 0
        diag = f"MACD {line[i]:.4g} hist {hist[i]:.4g}"
        if hist[i - 1] <= 0 < hist[i] and line[i] > 0 and c[i] > e50[i] and _t(ctx, "long"):
            return "long", sl, tp, diag, 64
        if hist[i - 1] >= 0 > hist[i] and line[i] < 0 and c[i] < e50[i] and _t(ctx, "short"):
            return "short", sl, tp, diag, 64
        return None, None, None, diag, 0
    return fn


reg("macd_12_26", "momentum", TREND, "MACD(12,26,9) histogram lật dấu cùng phía 0")(_macd_flip("macd", "macd_hist"))
reg("macd_8_17", "momentum", TREND, "MACD nhanh (8,17,9) histogram lật dấu")(_macd_flip("macd2", "macd2_hist", 1.3, 2.4))


@reg("macd_zero", "momentum", TREND, "MACD line cắt đường 0 theo xu hướng")
def _macd_zero(ctx):
    i, ind = ctx["i"], ctx["ind"]
    line = ind["macd"]
    if None in (line[i], line[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"MACD {line[i]:.4g}"
    if line[i - 1] <= 0 < line[i] and _t(ctx, "long"):
        return "long", 1.5, 2.8, diag, 62
    if line[i - 1] >= 0 > line[i] and _t(ctx, "short"):
        return "short", 1.5, 2.8, diag, 62
    return None, None, None, diag, 0


@reg("roc_momentum", "momentum", TREND, "ROC(10) vượt ngưỡng động lượng theo xu hướng")
def _roc(ctx):
    i, ind = ctx["i"], ctx["ind"]
    r, a = ind["roc"], ind["atr"]
    if None in (r[i], r[i - 1], a[i]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"ROC10 {r[i]:+.2f}%"
    if r[i] > 0.6 and r[i] > r[i - 1] and _t(ctx, "long"):
        return "long", 1.4, 2.4, diag, 63
    if r[i] < -0.6 and r[i] < r[i - 1] and _t(ctx, "short"):
        return "short", 1.4, 2.4, diag, 63
    return None, None, None, diag, 0


@reg("rsi_trend", "momentum", TREND, "RSI giữ vùng xu hướng (50-70 tăng / 30-50 giảm) + giá phá đỉnh ngắn")
def _rsi_trend(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    r = ind["rsi"]
    if r[i] is None or i < 6:
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"RSI {r[i]:.0f}"
    if 50 <= r[i] <= 72 and c[i] > max(h[i - 5:i]) and _t(ctx, "long"):
        return "long", 1.3, 2.4, diag, 65
    if 28 <= r[i] <= 50 and c[i] < min(l[i - 5:i]) and _t(ctx, "short"):
        return "short", 1.3, 2.4, diag, 65
    return None, None, None, diag, 0


@reg("adx_di_cross", "momentum", TREND, "+DI/-DI cắt nhau khi ADX>20")
def _di(ctx):
    i, ind = ctx["i"], ctx["ind"]
    p, m, a = ind["pdi"], ind["mdi"], ind["adx"]
    if None in (p[i], m[i], p[i - 1], m[i - 1], a[i]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"+DI {p[i]:.0f} -DI {m[i]:.0f} ADX {a[i]:.0f}"
    if a[i] > 20 and p[i - 1] <= m[i - 1] and p[i] > m[i] and _t(ctx, "long"):
        return "long", 1.5, 2.8, diag, 68
    if a[i] > 20 and p[i - 1] >= m[i - 1] and p[i] < m[i] and _t(ctx, "short"):
        return "short", 1.5, 2.8, diag, 68
    return None, None, None, diag, 0


@reg("aroon_cross", "momentum", TREND, "Aroon Up/Down cắt nhau")
def _aroon(ctx):
    i, ind = ctx["i"], ctx["ind"]
    u, d = ind["aroon_up"], ind["aroon_dn"]
    if None in (u[i], d[i], u[i - 1], d[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"Aroon {u[i]:.0f}/{d[i]:.0f}"
    if u[i - 1] <= d[i - 1] and u[i] > d[i] and u[i] > 60 and _t(ctx, "long"):
        return "long", 1.5, 2.6, diag, 64
    if u[i - 1] >= d[i - 1] and u[i] < d[i] and d[i] > 60 and _t(ctx, "short"):
        return "short", 1.5, 2.6, diag, 64
    return None, None, None, diag, 0


@reg("psar_flip", "momentum", TREND, "Parabolic SAR lật chiều")
def _psar(ctx):
    i, ind = ctx["i"], ctx["ind"]
    s = ind["psar"]
    if None in (s[i], s[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"PSAR {'dưới giá' if s[i] == 1 else 'trên giá'}"
    if s[i - 1] == -1 and s[i] == 1 and _t(ctx, "long"):
        return "long", 1.4, 2.6, diag, 64
    if s[i - 1] == 1 and s[i] == -1 and _t(ctx, "short"):
        return "short", 1.4, 2.6, diag, 64
    return None, None, None, diag, 0


def _supertrend(key, sl, tp, score):
    def fn(ctx):
        i, ind = ctx["i"], ctx["ind"]
        st, vs = ind[key], ind["vsma"]
        if None in (st[i], st[i - 1], vs[i]):
            return None, None, None, "thiếu dữ liệu", 0
        vol_ok = ctx["v"][i] >= 0.7 * vs[i]
        diag = f"Supertrend {'UP' if st[i] == 1 else 'DOWN'}"
        if st[i - 1] == -1 and st[i] == 1 and vol_ok and _t(ctx, "long"):
            return "long", sl, tp, diag, score
        if st[i - 1] == 1 and st[i] == -1 and vol_ok and _t(ctx, "short"):
            return "short", sl, tp, diag, score
        return None, None, None, diag, 0
    return fn


reg("supertrend_10_3", "momentum", TREND, "Supertrend(10,3) lật chiều")(_supertrend("supertrend", 1.6, 3.2, 72))
reg("supertrend_7_25", "momentum", TREND, "Supertrend nhanh (7,2.5) lật chiều")(_supertrend("st_fast", 1.3, 2.4, 66))
reg("supertrend_14_35", "momentum", TREND, "Supertrend chậm (14,3.5) lật chiều")(_supertrend("st_slow", 1.9, 3.8, 74))


# ============================================================ BREAKOUT (12)
def _donchian(n, vol_min=1.3, buf=0.15):
    def fn(ctx):
        i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
        if i < n + 1 or ind["atr"][i] is None:
            return None, None, None, "chưa đủ nến", 0
        hi = max(h[i - n:i]); lo = min(l[i - n:i])
        vr = _vol_ratio(ctx, i)
        diag = f"Donchian{n} {lo:.4g}–{hi:.4g} vol {vr:.1f}x"
        if vr >= vol_min and c[i] > hi + buf * ind["atr"][i] and _t(ctx, "long"):
            return "long", 1.5, 3.0, diag, 65 + min(20, vr * 8)
        if vr >= vol_min and c[i] < lo - buf * ind["atr"][i] and _t(ctx, "short"):
            return "short", 1.5, 3.0, diag, 65 + min(20, vr * 8)
        return None, None, None, diag, 0
    return fn


reg("donchian_10", "breakout", TREND, "Phá Donchian 10 (Turtle ngắn)")(_donchian(10))
reg("donchian_20", "breakout", TREND, "Phá Donchian 20 (Turtle chuẩn)")(_donchian(20))
reg("donchian_55", "breakout", TREND, "Phá Donchian 55 (Turtle dài)")(_donchian(55, 1.1, 0.1))


@reg("keltner_breakout", "breakout", TREND, "Đóng ngoài kênh Keltner (EMA20 ± 2ATR)")
def _kelt(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    ku, kl = ind["kelt_up"], ind["kelt_lo"]
    if None in (ku[i], kl[i]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"Keltner {kl[i]:.4g}–{ku[i]:.4g}"
    if c[i] > ku[i] and _t(ctx, "long"):
        return "long", 1.4, 2.8, diag, 66
    if c[i] < kl[i] and _t(ctx, "short"):
        return "short", 1.4, 2.8, diag, 66
    return None, None, None, diag, 0


@reg("bb_breakout", "breakout", TREND, "Đóng ngoài Bollinger(20,2) theo xu hướng + volume")
def _bbb(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    mid, sd = ind["sma20"], ind["sd20"]
    if None in (mid[i], sd[i]):
        return None, None, None, "thiếu dữ liệu", 0
    up, lo = mid[i] + 2 * sd[i], mid[i] - 2 * sd[i]
    vr = _vol_ratio(ctx, i)
    diag = f"BB {lo:.4g}–{up:.4g} vol {vr:.1f}x"
    if c[i] > up and vr >= 1.1 and _t(ctx, "long"):
        return "long", 1.4, 2.8, diag, 66
    if c[i] < lo and vr >= 1.1 and _t(ctx, "short"):
        return "short", 1.4, 2.8, diag, 66
    return None, None, None, diag, 0


def _squeeze(pct_max):
    def fn(ctx):
        i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
        mid, sd, bw = ind["sma20"], ind["sd20"], ind["bw"]
        if None in (mid[i], sd[i]) or sd[i] <= 0 or i < 61:
            return None, None, None, "thiếu dữ liệu", 0
        seg = [x for x in bw[i - 60:i] if x is not None]
        if len(seg) < 30 or bw[i - 1] is None:
            return None, None, None, "thiếu dữ liệu", 0
        pct = 100 * sum(1 for x in seg if x <= bw[i - 1]) / len(seg)
        up, lo = mid[i] + 2 * sd[i], mid[i] - 2 * sd[i]
        vr = _vol_ratio(ctx, i)
        diag = f"BB width phân vị {pct:.0f}% vol {vr:.1f}x"
        if pct > pct_max or vr < 1.2 or not _nv(ctx):
            return None, None, None, diag, 0
        if c[i] > up:
            return "long", 1.3, 2.6, diag, 70 + min(20, vr * 8)
        if c[i] < lo:
            return "short", 1.3, 2.6, diag, 70 + min(20, vr * 8)
        return None, None, None, diag, 0
    return fn


reg("squeeze_25", "breakout", ALLR, "Nén Bollinger (phân vị ≤25%) rồi bung")(_squeeze(25))
reg("squeeze_15", "breakout", ALLR, "Nén Bollinger chặt (phân vị ≤15%) rồi bung")(_squeeze(15))


@reg("nr7_breakout", "breakout", ALLR, "Nến NR7 (biên độ hẹp nhất 7 nến) rồi phá biên")
def _nr7(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    if i < 9:
        return None, None, None, "chưa đủ nến", 0
    ranges = [h[j] - l[j] for j in range(i - 7, i)]
    if ranges[-1] > min(ranges):
        return None, None, None, "nến trước không phải NR7", 0
    diag = f"NR7 biên {l[i - 1]:.4g}–{h[i - 1]:.4g}"
    if c[i] > h[i - 1] and _nv(ctx):
        return "long", 1.2, 2.4, diag, 68
    if c[i] < l[i - 1] and _nv(ctx):
        return "short", 1.2, 2.4, diag, 68
    return None, None, None, diag, 0


@reg("inside_bar", "breakout", TREND, "Inside bar rồi phá biên nến mẹ theo xu hướng")
def _inside(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if i < 2:
        return None, None, None, "chưa đủ nến", 0
    if not (h[i - 1] < h[i - 2] and l[i - 1] > l[i - 2]):
        return None, None, None, "không phải inside bar", 0
    diag = f"inside bar biên {l[i - 2]:.4g}–{h[i - 2]:.4g}"
    if c[i] > h[i - 2] and _t(ctx, "long"):
        return "long", 1.2, 2.4, diag, 66
    if c[i] < l[i - 2] and _t(ctx, "short"):
        return "short", 1.2, 2.4, diag, 66
    return None, None, None, diag, 0


@reg("atr_expansion", "breakout", TREND, "ATR mở rộng >1.5× trung bình + đóng phá biên 10 nến")
def _atr_exp(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    a = ind["atr"]
    if a[i] is None or i < 31:
        return None, None, None, "thiếu dữ liệu", 0
    avg = sum(x for x in a[i - 20:i] if x) / 20
    diag = f"ATR {a[i]:.4g} vs TB20 {avg:.4g}"
    if a[i] < 1.5 * avg:
        return None, None, None, diag, 0
    if c[i] > max(h[i - 10:i]) and _t(ctx, "long"):
        return "long", 1.6, 3.0, diag, 70
    if c[i] < min(l[i - 10:i]) and _t(ctx, "short"):
        return "short", 1.6, 3.0, diag, 70
    return None, None, None, diag, 0


@reg("vol_climax_break", "breakout", TREND, "Volume bùng nổ ≥2.5× + đóng phá biên 20 nến")
def _volclimax(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    vr = _vol_ratio(ctx, i)
    diag = f"vol {vr:.1f}x"
    if vr < 2.5 or i < 21:
        return None, None, None, diag, 0
    if c[i] > max(h[i - 20:i]) and _t(ctx, "long"):
        return "long", 1.5, 3.0, diag, 72
    if c[i] < min(l[i - 20:i]) and _t(ctx, "short"):
        return "short", 1.5, 3.0, diag, 72
    return None, None, None, diag, 0


@reg("range_break_retest", "breakout", TREND, "Phá biên 20 nến rồi retest giữ được biên")
def _retest(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if i < 24:
        return None, None, None, "chưa đủ nến", 0
    hi = max(h[i - 23:i - 3]); lo = min(l[i - 23:i - 3])
    broke_up = any(c[j] > hi for j in range(i - 3, i))
    broke_dn = any(c[j] < lo for j in range(i - 3, i))
    diag = f"biên cũ {lo:.4g}–{hi:.4g}"
    if broke_up and l[i] <= hi * 1.002 and c[i] > hi and _t(ctx, "long"):
        return "long", 1.2, 2.8, diag, 74
    if broke_dn and h[i] >= lo * 0.998 and c[i] < lo and _t(ctx, "short"):
        return "short", 1.2, 2.8, diag, 74
    return None, None, None, diag, 0


# ============================================================ PULLBACK (7)
def _ema_pullback(ema_key, tol=0.25):
    def fn(ctx):
        i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
        e9, em, r, a = ind["e9"], ind[ema_key], ind["rsi"], ind["atr"]
        if None in (e9[i], em[i], r[i], a[i], e9[i - 1], r[i - 1]) or i < 4:
            return None, None, None, "thiếu dữ liệu", 0
        tl = any(l[j] <= em[j] + tol * a[j] for j in range(i - 3, i + 1) if em[j] and a[j])
        ts = any(h[j] >= em[j] - tol * a[j] for j in range(i - 3, i + 1) if em[j] and a[j])
        bl = c[i - 1] <= e9[i - 1] and c[i] > e9[i] and r[i] > r[i - 1]
        bs = c[i - 1] >= e9[i - 1] and c[i] < e9[i] and r[i] < r[i - 1]
        diag = f"hồi về {ema_key}, RSI {r[i]:.0f}"
        if _t(ctx, "long") and tl and bl and 42 <= r[i] <= 68:
            return "long", 1.2, 3.0, diag, 74
        if _t(ctx, "short") and ts and bs and 32 <= r[i] <= 58:
            return "short", 1.2, 3.0, diag, 74
        return None, None, None, diag, 0
    return fn


reg("pullback_ema21", "pullback", TREND, "Hồi về EMA21 rồi bật lại theo xu hướng")(_ema_pullback("e21"))
reg("pullback_ema50", "pullback", TREND, "Hồi sâu về EMA50 rồi bật lại")(_ema_pullback("e50", 0.35))


@reg("pullback_vwap", "pullback", TREND, "Hồi về VWAP(48) rồi bật lại theo xu hướng")
def _pb_vwap(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    vw, a = ind["vwap"], ind["atr"]
    if None in (vw[i], a[i]) or i < 3:
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"VWAP {vw[i]:.4g}"
    if _t(ctx, "long") and min(l[i - 2:i + 1]) <= vw[i] + 0.2 * a[i] and c[i] > vw[i] and c[i] > c[i - 1]:
        return "long", 1.2, 2.8, diag, 72
    if _t(ctx, "short") and max(h[i - 2:i + 1]) >= vw[i] - 0.2 * a[i] and c[i] < vw[i] and c[i] < c[i - 1]:
        return "short", 1.2, 2.8, diag, 72
    return None, None, None, diag, 0


def _fib(level):
    def fn(ctx):
        i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
        a = ind["atr"]
        if a[i] is None or i < 21:
            return None, None, None, "chưa đủ nến", 0
        hi = max(h[i - 20:i + 1]); lo = min(l[i - 20:i + 1])
        rng = hi - lo
        if rng <= 0:
            return None, None, None, "biên độ 0", 0
        fib_up = hi - level * rng    # mức hồi của sóng tăng
        fib_dn = lo + level * rng
        diag = f"Fib {level:.3f}: {fib_up:.4g}/{fib_dn:.4g}"
        if _t(ctx, "long") and abs(l[i] - fib_up) <= 0.35 * a[i] and c[i] > fib_up and c[i] > c[i - 1]:
            return "long", 1.2, 3.0, diag, 70
        if _t(ctx, "short") and abs(h[i] - fib_dn) <= 0.35 * a[i] and c[i] < fib_dn and c[i] < c[i - 1]:
            return "short", 1.2, 3.0, diag, 70
        return None, None, None, diag, 0
    return fn


reg("fib_382", "pullback", TREND, "Bật tại Fibonacci 38.2% của sóng 20 nến")(_fib(0.382))
reg("fib_500", "pullback", TREND, "Bật tại Fibonacci 50%")(_fib(0.5))
reg("fib_618", "pullback", TREND, "Bật tại Fibonacci 61.8% (vùng vàng)")(_fib(0.618))


@reg("bull_flag", "pullback", TREND, "Cờ tăng/giảm: xung mạnh + tích lũy hẹp + phá biên tích lũy")
def _flag(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    a = ind["atr"]
    if a[i] is None or i < 16:
        return None, None, None, "chưa đủ nến", 0
    impulse = c[i - 5] - c[i - 12]
    cons_hi = max(h[i - 5:i]); cons_lo = min(l[i - 5:i])
    diag = f"xung {impulse:+.4g}, tích lũy {cons_lo:.4g}–{cons_hi:.4g}"
    if impulse > 2.0 * a[i] and (cons_hi - cons_lo) < 1.2 * a[i] and c[i] > cons_hi and _t(ctx, "long"):
        return "long", 1.2, 3.0, diag, 74
    if impulse < -2.0 * a[i] and (cons_hi - cons_lo) < 1.2 * a[i] and c[i] < cons_lo and _t(ctx, "short"):
        return "short", 1.2, 3.0, diag, 74
    return None, None, None, diag, 0


# ============================================================ STRUCTURE (6)
@reg("ichimoku_tk", "structure", TREND, "Tenkan cắt Kijun phía trên/dưới mây")
def _ichi_tk(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    tk, kj, ca, cb = ind["tenkan"], ind["kijun"], ind["cloud_a"], ind["cloud_b"]
    if None in (tk[i], kj[i], tk[i - 1], kj[i - 1], ca[i], cb[i]):
        return None, None, None, "thiếu dữ liệu", 0
    top, bot = max(ca[i], cb[i]), min(ca[i], cb[i])
    diag = f"Tenkan {tk[i]:.4g} Kijun {kj[i]:.4g} mây {bot:.4g}–{top:.4g}"
    if tk[i - 1] <= kj[i - 1] and tk[i] > kj[i] and c[i] > top and _t(ctx, "long"):
        return "long", 1.5, 3.0, diag, 72
    if tk[i - 1] >= kj[i - 1] and tk[i] < kj[i] and c[i] < bot and _t(ctx, "short"):
        return "short", 1.5, 3.0, diag, 72
    return None, None, None, diag, 0


@reg("ichimoku_cloud", "structure", TREND, "Giá phá mây Ichimoku (Kumo breakout)")
def _ichi_cloud(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    ca, cb = ind["cloud_a"], ind["cloud_b"]
    if None in (ca[i], cb[i], ca[i - 1], cb[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    top, bot = max(ca[i], cb[i]), min(ca[i], cb[i])
    ptop, pbot = max(ca[i - 1], cb[i - 1]), min(ca[i - 1], cb[i - 1])
    diag = f"mây {bot:.4g}–{top:.4g}"
    if c[i - 1] <= ptop and c[i] > top and _t(ctx, "long"):
        return "long", 1.6, 3.2, diag, 70
    if c[i - 1] >= pbot and c[i] < bot and _t(ctx, "short"):
        return "short", 1.6, 3.2, diag, 70
    return None, None, None, diag, 0


@reg("bos_swing", "structure", TREND, "Phá cấu trúc (BOS): đóng vượt đỉnh/đáy swing gần nhất")
def _bos(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    sh, sl_ = ind["swing_hi"], ind["swing_lo"]
    if None in (sh[i], sl_[i]):
        return None, None, None, "chưa có swing", 0
    diag = f"swing {sl_[i]:.4g}–{sh[i]:.4g}"
    if c[i - 1] <= sh[i] and c[i] > sh[i] and _t(ctx, "long"):
        return "long", 1.3, 2.8, diag, 72
    if c[i - 1] >= sl_[i] and c[i] < sl_[i] and _t(ctx, "short"):
        return "short", 1.3, 2.8, diag, 72
    return None, None, None, diag, 0


@reg("liquidity_sweep", "structure", ALLR, "Quét thanh khoản: râu vượt swing rồi đóng ngược lại")
def _sweep(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    sh, sl_ = ind["swing_hi"], ind["swing_lo"]
    if None in (sh[i], sl_[i]):
        return None, None, None, "chưa có swing", 0
    diag = f"swing {sl_[i]:.4g}–{sh[i]:.4g}"
    if h[i] > sh[i] and c[i] < sh[i] and _nv(ctx):
        return "short", 1.1, 2.2, diag, 70
    if l[i] < sl_[i] and c[i] > sl_[i] and _nv(ctx):
        return "long", 1.1, 2.2, diag, 70
    return None, None, None, diag, 0


@reg("order_block", "structure", TREND, "Bật tại order block (nến ngược cuối trước xung)")
def _ob(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    a = ind["atr"]
    if a[i] is None or i < 12:
        return None, None, None, "chưa đủ nến", 0
    diag = "tìm OB trong 10 nến"
    for j in range(i - 3, i - 11, -1):
        if j < 1:
            break
        # OB tăng: nến giảm cuối trước xung tăng >1.5ATR trong 3 nến sau
        if c[j] < c[j - 1] and max(c[j + 1:j + 4]) - c[j] > 1.5 * a[i]:
            if l[i] <= h[j] and c[i] > h[j] and _t(ctx, "long"):
                return "long", 1.2, 2.8, f"OB tăng {l[j]:.4g}–{h[j]:.4g}", 72
        if c[j] > c[j - 1] and c[j] - min(c[j + 1:j + 4]) > 1.5 * a[i]:
            if h[i] >= l[j] and c[i] < l[j] and _t(ctx, "short"):
                return "short", 1.2, 2.8, f"OB giảm {l[j]:.4g}–{h[j]:.4g}", 72
    return None, None, None, diag, 0


@reg("engulfing_trend", "structure", TREND, "Nến nhấn chìm (engulfing) theo xu hướng")
def _engulf(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if i < 2:
        return None, None, None, "chưa đủ nến", 0
    o = ctx["o"]
    diag = "engulfing"
    if c[i - 1] < o[i - 1] and c[i] > o[i] and c[i] >= o[i - 1] and o[i] <= c[i - 1] and _t(ctx, "long"):
        return "long", 1.2, 2.4, diag, 66
    if c[i - 1] > o[i - 1] and c[i] < o[i] and c[i] <= o[i - 1] and o[i] >= c[i - 1] and _t(ctx, "short"):
        return "short", 1.2, 2.4, diag, 66
    return None, None, None, diag, 0


# ============================================================ MEANREV (17)
def _rsi_rev(lo, hi, key="rsi", sl=1.2):
    def fn(ctx):
        i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
        r, mid, sd, a = ind[key], ind["sma20"], ind["sd20"], ind["atr"]
        if None in (r[i], mid[i], sd[i], a[i]) or not _r(ctx):
            return None, None, None, f"RSI {r[i]:.0f}" if r[i] is not None else "thiếu dữ liệu", 0
        up, dn = mid[i] + 2 * sd[i], mid[i] - 2 * sd[i]
        diag = f"RSI {r[i]:.0f} BB {dn:.4g}–{up:.4g}"
        if c[i] < dn and r[i] <= lo:
            return "long", sl, max(1.0, (mid[i] - c[i]) / a[i]), diag, 64 + (lo - r[i]) * 0.4
        if c[i] > up and r[i] >= hi:
            return "short", sl, max(1.0, (c[i] - mid[i]) / a[i]), diag, 64 + (r[i] - hi) * 0.4
        return None, None, None, diag, 0
    return fn


reg("rsi_rev_30", "meanrev", RANGE, "RSI≤30/≥70 + ngoài Bollinger khi đi ngang")(_rsi_rev(30, 70))
reg("rsi_rev_25", "meanrev", RANGE, "RSI≤25/≥75 + ngoài Bollinger")(_rsi_rev(25, 75))
reg("rsi_rev_20", "meanrev", RANGE, "RSI≤20/≥80 cực trị + ngoài Bollinger")(_rsi_rev(20, 80, sl=1.4))
reg("rsi2_rev", "meanrev", RANGE, "RSI(2) cực trị <10/>90 hồi quy nhanh")(_rsi_rev(10, 90, key="rsi2", sl=1.0))


def _stoch_rev(lo, hi):
    def fn(ctx):
        i, ind = ctx["i"], ctx["ind"]
        k, d = ind["stoch_k"], ind["stoch_d"]
        if None in (k[i], d[i], k[i - 1], d[i - 1]) or not _r(ctx):
            return None, None, None, "thiếu dữ liệu", 0
        diag = f"Stoch K {k[i]:.0f}/D {d[i]:.0f}"
        if k[i - 1] <= d[i - 1] and k[i] > d[i] and k[i] < lo:
            return "long", 1.1, 1.8, diag, 62
        if k[i - 1] >= d[i - 1] and k[i] < d[i] and k[i] > hi:
            return "short", 1.1, 1.8, diag, 62
        return None, None, None, diag, 0
    return fn


reg("stoch_22", "meanrev", RANGE, "Stochastic cắt lên từ <22 / xuống từ >78")(_stoch_rev(22, 78))
reg("stoch_15", "meanrev", RANGE, "Stochastic cực trị <15/>85")(_stoch_rev(15, 85))


@reg("williams_rev", "meanrev", RANGE, "Williams %R cực trị -90/-10 quay đầu")
def _willr(ctx):
    i, ind = ctx["i"], ctx["ind"]
    w = ind["willr"]
    if None in (w[i], w[i - 1]) or not _r(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"%R {w[i]:.0f}"
    if w[i - 1] <= -90 and w[i] > -90:
        return "long", 1.1, 1.8, diag, 62
    if w[i - 1] >= -10 and w[i] < -10:
        return "short", 1.1, 1.8, diag, 62
    return None, None, None, diag, 0


@reg("cci_rev", "meanrev", RANGE, "CCI vượt ±150 rồi quay về trong ±100")
def _cci(ctx):
    i, ind = ctx["i"], ctx["ind"]
    x = ind["cci"]
    if None in (x[i], x[i - 1]) or not _r(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"CCI {x[i]:.0f}"
    if x[i - 1] <= -150 and x[i] > -100:
        return "long", 1.1, 1.8, diag, 63
    if x[i - 1] >= 150 and x[i] < 100:
        return "short", 1.1, 1.8, diag, 63
    return None, None, None, diag, 0


@reg("mfi_rev", "meanrev", RANGE, "MFI cực trị <15/>85 quay đầu")
def _mfi(ctx):
    i, ind = ctx["i"], ctx["ind"]
    m = ind["mfi"]
    if None in (m[i], m[i - 1]) or not _r(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"MFI {m[i]:.0f}"
    if m[i - 1] <= 15 and m[i] > 15:
        return "long", 1.1, 1.8, diag, 62
    if m[i - 1] >= 85 and m[i] < 85:
        return "short", 1.1, 1.8, diag, 62
    return None, None, None, diag, 0


def _bb_rev(mult):
    def fn(ctx):
        i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
        mid, sd, a = ind["sma20"], ind["sd20"], ind["atr"]
        if None in (mid[i], sd[i], a[i]) or not _r(ctx):
            return None, None, None, "thiếu dữ liệu", 0
        up, dn = mid[i] + mult * sd[i], mid[i] - mult * sd[i]
        diag = f"BB{mult} {dn:.4g}–{up:.4g}"
        if c[i] < dn and c[i] > c[i - 1]:
            return "long", 1.2, max(1.0, (mid[i] - c[i]) / a[i]), diag, 64
        if c[i] > up and c[i] < c[i - 1]:
            return "short", 1.2, max(1.0, (c[i] - mid[i]) / a[i]), diag, 64
        return None, None, None, diag, 0
    return fn


reg("bb_rev_2", "meanrev", RANGE, "Đóng ngoài Bollinger 2σ rồi quay đầu về giữa dải")(_bb_rev(2.0))
reg("bb_rev_25", "meanrev", RANGE, "Đóng ngoài Bollinger 2.5σ (cực trị) quay đầu")(_bb_rev(2.5))


@reg("keltner_rev", "meanrev", RANGE, "Chạm biên Keltner rồi đóng ngược vào kênh")
def _kelt_rev(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    ku, kl, km = ind["kelt_up"], ind["kelt_lo"], ind["kelt_mid"]
    if None in (ku[i], kl[i], km[i]) or not _r(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"Keltner {kl[i]:.4g}–{ku[i]:.4g}"
    if c[i - 1] < kl[i - 1] and c[i] > kl[i]:
        return "long", 1.1, 1.8, diag, 62
    if c[i - 1] > ku[i - 1] and c[i] < ku[i]:
        return "short", 1.1, 1.8, diag, 62
    return None, None, None, diag, 0


def _vwap_dev(mult):
    def fn(ctx):
        i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
        vw, a = ind["vwap"], ind["atr"]
        if None in (vw[i], a[i]) or not _r(ctx):
            return None, None, None, "thiếu dữ liệu", 0
        dev = (c[i] - vw[i]) / a[i]
        diag = f"lệch VWAP {dev:+.1f} ATR"
        if dev <= -mult and c[i] > c[i - 1]:
            return "long", 1.1, mult, diag, 63
        if dev >= mult and c[i] < c[i - 1]:
            return "short", 1.1, mult, diag, 63
        return None, None, None, diag, 0
    return fn


reg("vwap_dev_15", "meanrev", RANGE, "Giá lệch VWAP ≥1.5 ATR quay về")(_vwap_dev(1.5))
reg("vwap_dev_2", "meanrev", RANGE, "Giá lệch VWAP ≥2 ATR quay về")(_vwap_dev(2.0))


@reg("donchian_mid_rev", "meanrev", RANGE, "Chạm biên Donchian 20 quay về giữa kênh")
def _don_mid(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if i < 21 or not _r(ctx):
        return None, None, None, "chưa đủ nến", 0
    hi = max(h[i - 20:i]); lo = min(l[i - 20:i])
    diag = f"Donchian {lo:.4g}–{hi:.4g}"
    if c[i] <= lo * 1.001 and c[i] > c[i - 1]:
        return "long", 1.1, 1.6, diag, 60
    if c[i] >= hi * 0.999 and c[i] < c[i - 1]:
        return "short", 1.1, 1.6, diag, 60
    return None, None, None, diag, 0


@reg("pivot_bounce", "meanrev", RANGE, "Bật tại pivot S1/R1 của ngày UTC trước")
def _pivot(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    a, times = ind["atr"], ctx["times"]
    if a[i] is None or i < 30:
        return None, None, None, "chưa đủ nến", 0
    day = datetime.datetime.utcfromtimestamp(times[i]).date()
    seg = []
    last_day = None
    for j in range(i - 1, max(-1, i - 3000), -1):
        d = datetime.datetime.utcfromtimestamp(times[j]).date()
        if d >= day:
            continue
        if last_day is None:
            last_day = d
        if d != last_day:
            break
        seg.append(j)
    if len(seg) < 10:
        return None, None, None, "chưa đủ dữ liệu ngày trước", 0
    ph, pl, pc = max(h[j] for j in seg), min(l[j] for j in seg), c[seg[-1]]
    piv = (ph + pl + pc) / 3
    s1, r1 = 2 * piv - ph, 2 * piv - pl
    diag = f"Pivot {piv:.4g} S1 {s1:.4g} R1 {r1:.4g}"
    if not _r(ctx):
        return None, None, None, diag, 0
    if abs(l[i] - s1) <= 0.3 * a[i] and c[i] > s1 and c[i] > c[i - 1]:
        return "long", 1.1, 1.8, diag, 63
    if abs(h[i] - r1) <= 0.3 * a[i] and c[i] < r1 and c[i] < c[i - 1]:
        return "short", 1.1, 1.8, diag, 63
    return None, None, None, diag, 0


@reg("pctb_rev", "meanrev", RANGE, "%B Bollinger vượt 1/0 rồi quay vào dải")
def _pctb(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    mid, sd = ind["sma20"], ind["sd20"]
    if None in (mid[i], sd[i], mid[i - 1], sd[i - 1]) or sd[i] == 0 or not _r(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    def pb(j):
        up, dn = mid[j] + 2 * sd[j], mid[j] - 2 * sd[j]
        return (c[j] - dn) / (up - dn) if up > dn else 0.5
    diag = f"%B {pb(i):.2f}"
    if pb(i - 1) < 0 and pb(i) > 0:
        return "long", 1.1, 1.6, diag, 60
    if pb(i - 1) > 1 and pb(i) < 1:
        return "short", 1.1, 1.6, diag, 60
    return None, None, None, diag, 0


# ============================================================ NEWS / EVENT (10)
def _news_candle(ctx, j):
    """Nến 'tin': biên độ ≥2.2×ATR trước đó hoặc volume z-score ≥3."""
    ind = ctx["ind"]
    a = ind["atr"][j - 1] if j >= 1 else None
    if not a:
        return False
    rng = ctx["h"][j] - ctx["l"][j]
    vz = ind["vol_z"][j] or 0
    return rng >= 2.2 * a or vz >= 3.0


@reg("news_ride", "news", ALLR, "Đi theo nến tin: đóng ở phần tư mạnh của nến tin thì tiếp diễn")
def _news_ride(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if not _news_candle(ctx, i) or not _nv(ctx):
        return None, None, None, "không phải nến tin", 0
    rng = h[i] - l[i]
    if rng <= 0:
        return None, None, None, "biên độ 0", 0
    pos = (c[i] - l[i]) / rng
    diag = f"nến tin, đóng tại {pos:.0%} biên độ"
    if pos >= 0.75:
        return "long", 1.6, 2.4, diag, 70
    if pos <= 0.25:
        return "short", 1.6, 2.4, diag, 70
    return None, None, None, diag, 0


@reg("news_fade", "news", ALLR, "Fade nến tin bị từ chối: râu dài + đóng ngược quá nửa biên độ")
def _news_fade(ctx):
    i, c, h, l, o = ctx["i"], ctx["c"], ctx["h"], ctx["l"], ctx["o"]
    if not _news_candle(ctx, i) or not _nv(ctx):
        return None, None, None, "không phải nến tin", 0
    rng = h[i] - l[i]
    if rng <= 0:
        return None, None, None, "biên độ 0", 0
    pos = (c[i] - l[i]) / rng
    diag = f"nến tin từ chối, đóng tại {pos:.0%}"
    if c[i] > o[i] and pos <= 0.45:
        return "short", 1.4, 2.2, diag, 68
    if c[i] < o[i] and pos >= 0.55:
        return "long", 1.4, 2.2, diag, 68
    return None, None, None, diag, 0


@reg("news_retest", "news", ALLR, "Phá biên nến tin trong 5 nến sau (retest breakout)")
def _news_retest(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if i < 6 or not _nv(ctx):
        return None, None, None, "chưa đủ nến", 0
    for j in range(i - 5, i):
        if _news_candle(ctx, j):
            if c[i] > h[j] and max(c[j + 1:i]) <= h[j]:
                return "long", 1.4, 2.6, f"phá đỉnh nến tin {h[j]:.4g}", 72
            if c[i] < l[j] and min(c[j + 1:i]) >= l[j]:
                return "short", 1.4, 2.6, f"phá đáy nến tin {l[j]:.4g}", 72
    return None, None, None, "chưa có nến tin gần", 0


@reg("news_drift", "news", ALLR, "Trôi sau tin: 3 nến đóng cùng hướng sau nến tin")
def _news_drift(ctx):
    i, c = ctx["i"], ctx["c"]
    if i < 5 or not _nv(ctx):
        return None, None, None, "chưa đủ nến", 0
    for j in range(i - 4, i - 2):
        if _news_candle(ctx, j):
            ups = all(c[k] > c[k - 1] for k in range(j + 1, i + 1))
            dns = all(c[k] < c[k - 1] for k in range(j + 1, i + 1))
            if ups:
                return "long", 1.4, 2.4, "3 nến tăng sau tin", 66
            if dns:
                return "short", 1.4, 2.4, "3 nến giảm sau tin", 66
    return None, None, None, "chưa có drift", 0


@reg("atr_spike_momo", "news", ALLR, "ATR nhảy ≥1.8× TB + đóng phá biên 5 nến (động lượng sự kiện)")
def _spike_momo(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    a = ind["atr"]
    if a[i] is None or i < 26 or not _nv(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    avg = sum(x for x in a[i - 20:i] if x) / 20
    diag = f"ATR {a[i] / avg:.1f}× TB"
    if a[i] < 1.8 * avg:
        return None, None, None, diag, 0
    if c[i] > max(h[i - 5:i]):
        return "long", 1.7, 2.6, diag, 68
    if c[i] < min(l[i - 5:i]):
        return "short", 1.7, 2.6, diag, 68
    return None, None, None, diag, 0


@reg("atr_spike_fade", "news", ALLR, "Fade cú nhảy ATR khi nến đóng ngược hướng nhảy")
def _spike_fade(ctx):
    i, ind, c, o = ctx["i"], ctx["ind"], ctx["c"], ctx["o"]
    a = ind["atr"]
    if a[i] is None or i < 26 or not _nv(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    avg = sum(x for x in a[i - 20:i] if x) / 20
    diag = f"ATR {a[i] / avg:.1f}× TB"
    if a[i] < 1.8 * avg:
        return None, None, None, diag, 0
    if c[i] < o[i] and c[i] > c[i - 1]:
        return "long", 1.5, 2.2, diag, 64
    if c[i] > o[i] and c[i] < c[i - 1]:
        return "short", 1.5, 2.2, diag, 64
    return None, None, None, diag, 0


@reg("vol_spike_rev", "news", ALLR, "Volume z≥3.5 + nến đảo chiều (climax)")
def _vol_rev(ctx):
    i, ind, c, o = ctx["i"], ctx["ind"], ctx["c"], ctx["o"]
    vz = ind["vol_z"][i]
    if vz is None or vz < 3.5 or not _nv(ctx):
        return None, None, None, f"vol z {vz}", 0
    diag = f"vol z {vz:.1f}"
    if c[i] > o[i] and c[i - 1] < o[i - 1]:
        return "long", 1.3, 2.2, diag, 66
    if c[i] < o[i] and c[i - 1] > o[i - 1]:
        return "short", 1.3, 2.2, diag, 66
    return None, None, None, diag, 0


def _gap(mode):
    def fn(ctx):
        i, ind, c, o = ctx["i"], ctx["ind"], ctx["c"], ctx["o"]
        a = ind["atr"]
        if a[i] is None or i < 2 or not _nv(ctx):
            return None, None, None, "thiếu dữ liệu", 0
        gap = (o[i] - c[i - 1]) / a[i]
        diag = f"gap {gap:+.1f} ATR"
        if mode == "cont":
            if gap >= 0.8 and c[i] > o[i]:
                return "long", 1.4, 2.4, diag, 64
            if gap <= -0.8 and c[i] < o[i]:
                return "short", 1.4, 2.4, diag, 64
        else:
            if gap >= 0.8 and c[i] < o[i]:
                return "short", 1.3, 2.0, diag, 62
            if gap <= -0.8 and c[i] > o[i]:
                return "long", 1.3, 2.0, diag, 62
        return None, None, None, diag, 0
    return fn


reg("gap_continuation", "news", ALLR, "Gap ≥0.8 ATR + đóng cùng hướng gap (tiếp diễn)")(_gap("cont"))
reg("gap_fade", "news", ALLR, "Gap ≥0.8 ATR + đóng ngược hướng (lấp gap)")(_gap("fade"))


@reg("vol_contraction_expansion", "news", ALLR, "ATR co hẹp 10 nến rồi nến mở rộng phá biên")
def _vce(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    a = ind["atr"]
    if a[i] is None or i < 32 or not _nv(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    recent = sum(x for x in a[i - 10:i] if x) / 10
    older = sum(x for x in a[i - 30:i - 10] if x) / 20
    diag = f"ATR gần {recent:.4g} vs cũ {older:.4g}"
    if recent > 0.75 * older:
        return None, None, None, diag, 0
    if c[i] > max(h[i - 10:i]) and (h[i] - l[i]) > 1.3 * a[i]:
        return "long", 1.3, 2.6, diag, 70
    if c[i] < min(l[i - 10:i]) and (h[i] - l[i]) > 1.3 * a[i]:
        return "short", 1.3, 2.6, diag, 70
    return None, None, None, diag, 0


# ============================================================ DIVERGENCE (3)
def _divergence(key, label):
    def fn(ctx):
        i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
        x = ind[key]
        if i < 16 or x[i] is None or not _nv(ctx):
            return None, None, None, "chưa đủ nến", 0
        # đáy/đỉnh giá trong 2 cửa sổ 7 nến
        w1 = range(i - 14, i - 7); w2 = range(i - 7, i + 1)
        lo1 = min(w1, key=lambda j: c[j]); lo2 = min(w2, key=lambda j: c[j])
        hi1 = max(w1, key=lambda j: c[j]); hi2 = max(w2, key=lambda j: c[j])
        diag = f"phân kỳ {label}"
        if c[lo2] < c[lo1] and x[lo2] is not None and x[lo1] is not None and x[lo2] > x[lo1] and c[i] > c[i - 1]:
            return "long", 1.2, 2.2, diag + " tăng", 66
        if c[hi2] > c[hi1] and x[hi2] is not None and x[hi1] is not None and x[hi2] < x[hi1] and c[i] < c[i - 1]:
            return "short", 1.2, 2.2, diag + " giảm", 66
        return None, None, None, diag, 0
    return fn


reg("rsi_divergence", "divergence", ALLR, "Phân kỳ RSI(14) với giá")(_divergence("rsi", "RSI"))
reg("macd_divergence", "divergence", ALLR, "Phân kỳ MACD histogram với giá")(_divergence("macd_hist", "MACD"))
reg("obv_divergence", "divergence", ALLR, "Phân kỳ OBV với giá")(_divergence("obv", "OBV"))


# ============================================================ PATTERN (5)
@reg("three_soldiers", "pattern", TREND, "Ba nến tăng/giảm liên tiếp thân dài (soldiers/crows)")
def _soldiers(ctx):
    i, c, o = ctx["i"], ctx["c"], ctx["o"]
    if i < 3:
        return None, None, None, "chưa đủ nến", 0
    ups = all(c[j] > o[j] and c[j] > c[j - 1] for j in range(i - 2, i + 1))
    dns = all(c[j] < o[j] and c[j] < c[j - 1] for j in range(i - 2, i + 1))
    diag = "3 nến cùng hướng"
    if ups and _t(ctx, "long"):
        return "long", 1.3, 2.2, diag, 62
    if dns and _t(ctx, "short"):
        return "short", 1.3, 2.2, diag, 62
    return None, None, None, diag, 0


@reg("hammer_star", "pattern", ALLR, "Hammer/shooting star tại cực trị Bollinger")
def _hammer(ctx):
    i, ind, c, h, l, o = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"], ctx["o"]
    mid, sd = ind["sma20"], ind["sd20"]
    if None in (mid[i], sd[i]) or not _nv(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    body = abs(c[i] - o[i]); rng = h[i] - l[i]
    if rng <= 0 or body <= 0:
        return None, None, None, "thân nến 0", 0
    lower_wick = min(o[i], c[i]) - l[i]
    upper_wick = h[i] - max(o[i], c[i])
    diag = f"râu dưới {lower_wick / body:.1f}× thân, râu trên {upper_wick / body:.1f}×"
    if lower_wick >= 2 * body and c[i] < mid[i] - 1.5 * sd[i]:
        return "long", 1.1, 2.0, diag, 64
    if upper_wick >= 2 * body and c[i] > mid[i] + 1.5 * sd[i]:
        return "short", 1.1, 2.0, diag, 64
    return None, None, None, diag, 0


@reg("marubozu", "pattern", TREND, "Marubozu (thân ≥85% biên độ) theo xu hướng + volume")
def _maru(ctx):
    i, c, h, l, o = ctx["i"], ctx["c"], ctx["h"], ctx["l"], ctx["o"]
    rng = h[i] - l[i]
    if rng <= 0:
        return None, None, None, "biên độ 0", 0
    body = abs(c[i] - o[i]) / rng
    diag = f"thân {body:.0%} biên độ"
    if body < 0.85 or _vol_ratio(ctx, i) < 1.2:
        return None, None, None, diag, 0
    if c[i] > o[i] and _t(ctx, "long"):
        return "long", 1.3, 2.2, diag, 64
    if c[i] < o[i] and _t(ctx, "short"):
        return "short", 1.3, 2.2, diag, 64
    return None, None, None, diag, 0


@reg("tweezer", "pattern", ALLR, "Tweezer top/bottom: hai đỉnh/đáy bằng nhau đảo chiều")
def _tweezer(ctx):
    i, ind, c, h, l, o = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"], ctx["o"]
    a = ind["atr"]
    if a[i] is None or i < 2 or not _nv(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    diag = "tweezer"
    if abs(h[i] - h[i - 1]) <= 0.1 * a[i] and c[i - 1] > o[i - 1] and c[i] < o[i]:
        return "short", 1.1, 2.0, diag + " đỉnh", 60
    if abs(l[i] - l[i - 1]) <= 0.1 * a[i] and c[i - 1] < o[i - 1] and c[i] > o[i]:
        return "long", 1.1, 2.0, diag + " đáy", 60
    return None, None, None, diag, 0


@reg("doji_break", "pattern", TREND, "Doji sau xung rồi phá biên doji theo xu hướng")
def _doji(ctx):
    i, c, h, l, o = ctx["i"], ctx["c"], ctx["h"], ctx["l"], ctx["o"]
    if i < 3:
        return None, None, None, "chưa đủ nến", 0
    rng = h[i - 1] - l[i - 1]
    if rng <= 0 or abs(c[i - 1] - o[i - 1]) > 0.1 * rng:
        return None, None, None, "nến trước không phải doji", 0
    diag = f"doji biên {l[i - 1]:.4g}–{h[i - 1]:.4g}"
    if c[i] > h[i - 1] and _t(ctx, "long"):
        return "long", 1.1, 2.2, diag, 62
    if c[i] < l[i - 1] and _t(ctx, "short"):
        return "short", 1.1, 2.2, diag, 62
    return None, None, None, diag, 0


# ============================================================ STAT (5)
@reg("zscore_rev", "stat", RANGE, "Z-score giá vs SMA20 vượt ±2 quay về")
def _zscore(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    mid, sd = ind["sma20"], ind["sd20"]
    if None in (mid[i], sd[i]) or sd[i] == 0 or not _r(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    z = (c[i] - mid[i]) / sd[i]
    diag = f"z {z:+.2f}"
    if z <= -2 and c[i] > c[i - 1]:
        return "long", 1.1, 1.8, diag, 62
    if z >= 2 and c[i] < c[i - 1]:
        return "short", 1.1, 1.8, diag, 62
    return None, None, None, diag, 0


@reg("linreg_channel_rev", "stat", RANGE, "Chạm biên kênh hồi quy tuyến tính 20 nến quay về")
def _lr_chan(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    lm, sd = ind["linreg_mid"], ind["sd20"]
    if None in (lm[i], sd[i]) or not _r(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"kênh LR {lm[i] - 2 * sd[i]:.4g}–{lm[i] + 2 * sd[i]:.4g}"
    if c[i] < lm[i] - 2 * sd[i] and c[i] > c[i - 1]:
        return "long", 1.1, 1.8, diag, 62
    if c[i] > lm[i] + 2 * sd[i] and c[i] < c[i - 1]:
        return "short", 1.1, 1.8, diag, 62
    return None, None, None, diag, 0


@reg("linreg_slope_trend", "stat", TREND, "Độ dốc hồi quy 20 nến mạnh + giá phá đỉnh ngắn")
def _lr_slope(ctx):
    i, ind, c, h, l = ctx["i"], ctx["ind"], ctx["c"], ctx["h"], ctx["l"]
    s = ind["linreg_slope"]
    if s[i] is None or i < 6:
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"slope {s[i]:+.2f} ATR/nến"
    if s[i] > 0.12 and c[i] > max(h[i - 5:i]) and _t(ctx, "long"):
        return "long", 1.4, 2.6, diag, 64
    if s[i] < -0.12 and c[i] < min(l[i - 5:i]) and _t(ctx, "short"):
        return "short", 1.4, 2.6, diag, 64
    return None, None, None, diag, 0


@reg("adaptive_ema", "stat", TREND, "EMA thích ứng (Kaufman-lite): giá cắt đường thích ứng theo xu hướng")
def _adapt(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    k = ind["kama"]
    if None in (k[i], k[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"KAMA {k[i]:.4g}"
    if c[i - 1] <= k[i - 1] and c[i] > k[i] and _t(ctx, "long"):
        return "long", 1.4, 2.6, diag, 64
    if c[i - 1] >= k[i - 1] and c[i] < k[i] and _t(ctx, "short"):
        return "short", 1.4, 2.6, diag, 64
    return None, None, None, diag, 0


@reg("donchian_width_exp", "stat", TREND, "Độ rộng Donchian mở rộng + phá biên (volatility breakout)")
def _dw_exp(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if i < 31:
        return None, None, None, "chưa đủ nến", 0
    w_now = max(h[i - 20:i]) - min(l[i - 20:i])
    w_old = max(h[i - 30:i - 10]) - min(l[i - 30:i - 10])
    diag = f"rộng kênh {w_now:.4g} vs {w_old:.4g}"
    if w_old <= 0 or w_now < 1.25 * w_old:
        return None, None, None, diag, 0
    if c[i] > max(h[i - 20:i]) and _t(ctx, "long"):
        return "long", 1.5, 2.8, diag, 66
    if c[i] < min(l[i - 20:i]) and _t(ctx, "short"):
        return "short", 1.5, 2.8, diag, 66
    return None, None, None, diag, 0


# ============================================================ SESSION (3) + ORB (1)
def _hour(ctx, j):
    return datetime.datetime.utcfromtimestamp(ctx["times"][j]).hour


def _session_range(ctx, i, h_from, h_to):
    """Đỉnh/đáy của phiên UTC [h_from,h_to) gần nhất trước nến i."""
    hs, ls = [], []
    day = datetime.datetime.utcfromtimestamp(ctx["times"][i]).date()
    for j in range(i - 1, max(-1, i - 200), -1):
        dt = datetime.datetime.utcfromtimestamp(ctx["times"][j])
        if dt.date() == day and h_from <= dt.hour < h_to:
            hs.append(ctx["h"][j]); ls.append(ctx["l"][j])
        elif hs and dt.date() != day:
            break
    if len(hs) < 3:
        return None, None
    return max(hs), min(ls)


@reg("london_breakout", "session", ALLR, "Phá biên phiên Á khi mở cửa London (07–10 UTC)")
def _london(ctx):
    i, c = ctx["i"], ctx["c"]
    if not (7 <= _hour(ctx, i) < 10) or not _nv(ctx):
        return None, None, None, "ngoài giờ London", 0
    hi, lo = _session_range(ctx, i, 0, 7)
    if hi is None:
        return None, None, None, "chưa có biên phiên Á", 0
    diag = f"biên Á {lo:.4g}–{hi:.4g}"
    if c[i] > hi:
        return "long", 1.3, 2.4, diag, 68
    if c[i] < lo:
        return "short", 1.3, 2.4, diag, 68
    return None, None, None, diag, 0


@reg("ny_breakout", "session", ALLR, "Phá biên phiên Âu khi mở cửa New York (13–16 UTC)")
def _ny(ctx):
    i, c = ctx["i"], ctx["c"]
    if not (13 <= _hour(ctx, i) < 16) or not _nv(ctx):
        return None, None, None, "ngoài giờ NY", 0
    hi, lo = _session_range(ctx, i, 7, 13)
    if hi is None:
        return None, None, None, "chưa có biên phiên Âu", 0
    diag = f"biên Âu {lo:.4g}–{hi:.4g}"
    if c[i] > hi:
        return "long", 1.3, 2.4, diag, 68
    if c[i] < lo:
        return "short", 1.3, 2.4, diag, 68
    return None, None, None, diag, 0


@reg("asia_fade", "session", RANGE, "Fade cực trị trong phiên Á (00–07 UTC) khi đi ngang")
def _asia_fade(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if not (0 <= _hour(ctx, i) < 7) or not _r(ctx) or i < 21:
        return None, None, None, "ngoài phiên Á/đang trend", 0
    hi = max(h[i - 20:i]); lo = min(l[i - 20:i])
    diag = f"biên Á {lo:.4g}–{hi:.4g}"
    if c[i] >= hi * 0.999 and c[i] < c[i - 1]:
        return "short", 1.0, 1.6, diag, 60
    if c[i] <= lo * 1.001 and c[i] > c[i - 1]:
        return "long", 1.0, 1.6, diag, 60
    return None, None, None, diag, 0


@reg("orb_1h", "session", ALLR, "Opening Range Breakout: phá biên giờ đầu ngày UTC")
def _orb(ctx):
    i, c = ctx["i"], ctx["c"]
    hr = _hour(ctx, i)
    if not (1 <= hr < 6) or not _nv(ctx):
        return None, None, None, "ngoài cửa sổ ORB", 0
    hi, lo = _session_range(ctx, i, 0, 1)
    if hi is None:
        return None, None, None, "chưa có opening range", 0
    diag = f"OR {lo:.4g}–{hi:.4g}"
    if c[i] > hi:
        return "long", 1.3, 2.4, diag, 66
    if c[i] < lo:
        return "short", 1.3, 2.4, diag, 66
    return None, None, None, diag, 0


# ============================================================ VOLATILITY / EXHAUSTION (5)
@reg("chandelier_flip", "momentum", TREND, "Chandelier Exit (ATR trailing) lật chiều")
def _chand(ctx):
    i, ind = ctx["i"], ctx["ind"]
    ch = ind["chandelier"]
    if None in (ch[i], ch[i - 1]):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"Chandelier {'UP' if ch[i] == 1 else 'DOWN'}"
    if ch[i - 1] == -1 and ch[i] == 1 and _t(ctx, "long"):
        return "long", 1.7, 3.2, diag, 68
    if ch[i - 1] == 1 and ch[i] == -1 and _t(ctx, "short"):
        return "short", 1.7, 3.2, diag, 68
    return None, None, None, diag, 0


@reg("vol_breakout_close", "breakout", TREND, "Đóng vượt đóng trước ≥0.5 ATR + volume ≥1.5×")
def _volbreak(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    a = ind["atr"]
    if a[i] is None:
        return None, None, None, "thiếu dữ liệu", 0
    move = (c[i] - c[i - 1]) / a[i]
    diag = f"đóng {move:+.1f} ATR vol {_vol_ratio(ctx, i):.1f}x"
    if move >= 0.5 and _vol_ratio(ctx, i) >= 1.5 and _t(ctx, "long"):
        return "long", 1.3, 2.2, diag, 64
    if move <= -0.5 and _vol_ratio(ctx, i) >= 1.5 and _t(ctx, "short"):
        return "short", 1.3, 2.2, diag, 64
    return None, None, None, diag, 0


@reg("range_expansion_ratio", "stat", TREND, "Biên độ nến ≥1.8× TB biên độ 20 + phá biên ngắn")
def _rer(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if i < 21:
        return None, None, None, "chưa đủ nến", 0
    avg = sum(h[j] - l[j] for j in range(i - 20, i)) / 20
    diag = f"biên độ {(h[i] - l[i]) / avg:.1f}× TB"
    if (h[i] - l[i]) < 1.8 * avg:
        return None, None, None, diag, 0
    if c[i] > max(h[i - 5:i]) and _t(ctx, "long"):
        return "long", 1.4, 2.4, diag, 64
    if c[i] < min(l[i - 5:i]) and _t(ctx, "short"):
        return "short", 1.4, 2.4, diag, 64
    return None, None, None, diag, 0


@reg("capitulation_rev", "news", ALLR, "Đầu hàng (capitulation): RSI cực trị + volume climax + nến đảo chiều")
def _capit(ctx):
    i, ind, c, o = ctx["i"], ctx["ind"], ctx["c"], ctx["o"]
    r, vz = ind["rsi"][i], ind["vol_z"][i]
    if None in (r, vz) or not _nv(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"RSI {r:.0f} vol z {vz:.1f}"
    if r <= 22 and vz >= 2.5 and c[i] > o[i]:
        return "long", 1.3, 2.2, diag, 68
    if r >= 78 and vz >= 2.5 and c[i] < o[i]:
        return "short", 1.3, 2.2, diag, 68
    return None, None, None, diag, 0


@reg("climax_exhaustion", "news", ALLR, "Kiệt sức climax: 3 nến cùng hướng biên độ tăng dần rồi nến ngược")
def _climax(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    if i < 4 or not _nv(ctx):
        return None, None, None, "chưa đủ nến", 0
    rngs = [h[j] - l[j] for j in range(i - 3, i)]
    diag = "climax"
    if all(c[j] > c[j - 1] for j in range(i - 3, i)) and rngs[0] < rngs[1] < rngs[2] and c[i] < c[i - 1]:
        return "short", 1.2, 2.0, diag + " đỉnh", 64
    if all(c[j] < c[j - 1] for j in range(i - 3, i)) and rngs[0] < rngs[1] < rngs[2] and c[i] > c[i - 1]:
        return "long", 1.2, 2.0, diag + " đáy", 64
    return None, None, None, diag, 0


# ============================================================ MULTI-TF PROXY + COMPOSITE (5)
@reg("ema200_pullback", "pullback", TREND, "Xu hướng lớn EMA200 + hồi về EMA21 bật lại")
def _e200pb(ctx):
    i, ind, c, l, h = ctx["i"], ctx["ind"], ctx["c"], ctx["l"], ctx["h"]
    e200, e21, a = ind["e200"], ind["e21"], ind["atr"]
    if None in (e200[i], e21[i], a[i]) or i < 3:
        return None, None, None, "thiếu dữ liệu", 0
    diag = f"EMA200 {e200[i]:.4g}"
    if c[i] > e200[i] and min(l[i - 2:i + 1]) <= e21[i] + 0.25 * a[i] and c[i] > e21[i] and c[i] > c[i - 1]:
        return "long", 1.3, 3.0, diag, 72
    if c[i] < e200[i] and max(h[i - 2:i + 1]) >= e21[i] - 0.25 * a[i] and c[i] < e21[i] and c[i] < c[i - 1]:
        return "short", 1.3, 3.0, diag, 72
    return None, None, None, diag, 0


@reg("trend_alignment", "composite", TREND, "Điểm căn chỉnh xu hướng: EMA50/200 + MACD + RSI + ADX cùng phía")
def _align(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    e50, e200, mh, r, a = ind["e50"], ind["e200"], ind["macd_hist"], ind["rsi"], ind["adx"]
    if None in (e50[i], e200[i], mh[i], r[i], a[i]):
        return None, None, None, "thiếu dữ liệu", 0
    score_l = sum([c[i] > e50[i], e50[i] > e200[i], mh[i] > 0, r[i] > 55, a[i] > 25])
    score_s = sum([c[i] < e50[i], e50[i] < e200[i], mh[i] < 0, r[i] < 45, a[i] > 25])
    diag = f"căn chỉnh tăng {score_l}/5 giảm {score_s}/5"
    if score_l == 5 and c[i] > c[i - 1]:
        return "long", 1.5, 3.0, diag, 80
    if score_s == 5 and c[i] < c[i - 1]:
        return "short", 1.5, 3.0, diag, 80
    return None, None, None, diag, 0


@reg("regime_strength_break", "composite", TREND, "Regime trend mạnh (strength≥70) + phá biên 10 nến")
def _rsb(ctx):
    i, c, h, l = ctx["i"], ctx["c"], ctx["h"], ctx["l"]
    rg = ctx["regime"]
    diag = f"regime {rg['name']} mạnh {rg['strength']}"
    if rg["strength"] < 70 or i < 11:
        return None, None, None, diag, 0
    if rg["direction"] == "long" and c[i] > max(h[i - 10:i]):
        return "long", 1.4, 2.8, diag, 76
    if rg["direction"] == "short" and c[i] < min(l[i - 10:i]):
        return "short", 1.4, 2.8, diag, 76
    return None, None, None, diag, 0


@reg("indicator_vote", "composite", ALLR, "Bỏ phiếu 5 chỉ báo (EMA/MACD/RSI/Stoch/ADX): ≥4 cùng phía")
def _vote(ctx):
    i, ind, c = ctx["i"], ctx["ind"], ctx["c"]
    e9, e21, mh, r, k, a = ind["e9"], ind["e21"], ind["macd_hist"], ind["rsi"], ind["stoch_k"], ind["adx"]
    if None in (e9[i], e21[i], mh[i], r[i], k[i], a[i]) or not _nv(ctx):
        return None, None, None, "thiếu dữ liệu", 0
    vl = sum([e9[i] > e21[i], mh[i] > 0, r[i] > 55, k[i] > 60, a[i] > 20 and ind["pdi"][i] and ind["mdi"][i] and ind["pdi"][i] > ind["mdi"][i]])
    vs = sum([e9[i] < e21[i], mh[i] < 0, r[i] < 45, k[i] < 40, a[i] > 20 and ind["pdi"][i] and ind["mdi"][i] and ind["pdi"][i] < ind["mdi"][i]])
    diag = f"phiếu tăng {vl}/5 giảm {vs}/5"
    if vl >= 4 and _t(ctx, "long"):
        return "long", 1.4, 2.6, diag, 74
    if vs >= 4 and _t(ctx, "short"):
        return "short", 1.4, 2.6, diag, 74
    return None, None, None, diag, 0


@reg("regime_switcher", "composite", ALLR, "Chuyển đổi theo regime: trend→pullback EMA21, range→RSI cực trị")
def _switch(ctx):
    rg = ctx["regime"]["name"]
    if rg in TREND:
        return _ema_pullback("e21")(ctx)
    if rg == "RANGE":
        return _rsi_rev(28, 72)(ctx)
    return None, None, None, f"regime {rg} — đứng ngoài", 0


# ============================================================ alias tương thích v2
ALIASES = {
    "ema": "ema_9_21", "breakout": "donchian_20", "pullback": "pullback_ema21",
    "macd": "macd_12_26", "supertrend": "supertrend_10_3", "squeeze": "squeeze_25",
    "meanrev": "rsi_rev_30", "stoch": "stoch_22",
}


def resolve(name):
    return ALIASES.get(name, name)


def catalog():
    return [{"name": n, "family": v["family"], "regimes": sorted(v["regimes"]), "desc": v["desc"]}
            for n, v in sorted(REGISTRY.items())]
