# -*- coding: utf-8 -*-
"""
Backtest đa khung v4: M1/M3/M5 đánh chính + M15/M60/H4 bias + điểm ≥ ngưỡng.

    python backtest_mtf.py                 # 30 ngày M1, BTC/ETH/SOL
    python backtest_mtf.py --days 45

Mô phỏng: quyết định tại đóng nến M1 i, vào ở mở M1 i+1; SL/TP xét theo M1;
phí taker 0.02% + trượt 0.01%/chiều; SL neo ATR M5; chặn SL < MIN_SL_BPS.
Quét ngưỡng điểm 60/65/70/75/80 và biến thể tắt bias để thấy tác dụng từng phần.
Chia train 70% / test 30% theo thời gian.
"""
import argparse
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mtf          # noqa: E402
import strategy as S  # noqa: E402
import strategies_lib as LIB  # noqa: E402

FEE_SIDE = 0.0002
SLIP_SIDE = 0.0001
MAX_HOLD_MIN = 240          # giữ tối đa 4 giờ
RISK_PCT = 1.0


class Cfg:
    sl_atr = 1.5
    tp_atr = 2.4
    min_rr = 1.3
    min_agree = 2
    confirm_window_min = 15
    single_strong = 82.0
    timeframe = "Min5"
    strategies = ["all"]
    mtf_mode = True
    score_threshold = 70.0
    min_sl_bps = 15.0


class Client:
    @staticmethod
    def round_price(symbol, price):
        return round(float(price), 8)


def fetch_m1(symbol, days):
    end = int(time.time())
    start = end - days * 86400
    rows = {}
    cur = start
    while cur < end:
        seg_end = min(end, cur + 60 * 1990)
        url = (f"https://contract.mexc.com/api/v1/contract/kline/{symbol}"
               f"?interval=Min1&start={cur}&end={seg_end}")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)["data"]
        for j, t in enumerate(data["time"]):
            rows[int(t)] = (float(data["open"][j]), float(data["high"][j]),
                            float(data["low"][j]), float(data["close"][j]),
                            float(data["vol"][j]))
        cur = seg_end
        time.sleep(0.12)
    ts = sorted(rows)
    return ts, [rows[t] for t in ts]


def build_score_series(ts, candles, cfg, client, names):
    """Tính điểm vào lệnh cho từng nến M1 (chỉ dùng dữ liệu đã đóng)."""
    tfs = {}
    for tf in ["Min1", "Min3", "Min5", "Min15", "Min60", "Hour4"]:
        tt, cc = (ts, candles) if tf == "Min1" else mtf.aggregate(ts, candles, mtf.TF_MIN[tf])
        tfs[tf] = (tt, cc, mtf.tf_ctx(tt, cc, cfg, client))
    # chỉ số nến cuối đã đóng của từng khung tại thời điểm t (mở nến M1 i)
    import bisect
    # tín hiệu từng khung theo chỉ số nến của khung đó
    tf_signals = {}
    tf_regimes = {}
    for tf in ["Min1", "Min3", "Min5"]:
        tt, cc, ctx = tfs[tf]
        sigs, regs = [], []
        for i in range(len(cc)):
            if i < 210:
                sigs.append([]); regs.append(None); continue
            fired, regime = mtf.evaluate_tf(ctx, i, names)
            sigs.append(fired); regs.append(regime)
        tf_signals[tf] = sigs
        tf_regimes[tf] = regs
    bias_regs = {}
    for tf in ["Min15", "Min60", "Hour4"]:
        tt, cc, ctx = tfs[tf]
        bias_regs[tf] = [mtf.regime_at(ctx, i) if i >= 80 else None for i in range(len(cc))]
    m5_atr = tfs["Min5"][2]["ind"]["atr"]
    series = []
    for i, t in enumerate(ts):
        if i < 1300:
            series.append(None); continue
        fired_by_tf = {}
        for tf in ["Min1", "Min3", "Min5"]:
            tt = tfs[tf][0]
            j = bisect.bisect_right(tt, t - mtf.TF_MIN[tf] * 60) - 1
            if j < 0:
                fired_by_tf[tf] = []; continue
            age_min = (t - tt[j]) / 60
            fired_by_tf[tf] = tf_signals[tf][j] if age_min <= mtf.SIGNAL_TTL_MIN[tf] + mtf.TF_MIN[tf] else []
        regimes = {}
        ok = True
        for tf in ["Min15", "Min60", "Hour4"]:
            tt = tfs[tf][0]
            j = bisect.bisect_right(tt, t - mtf.TF_MIN[tf] * 60) - 1
            if j < 0 or bias_regs[tf][j] is None:
                ok = False; break
            regimes[tf] = bias_regs[tf][j]
        if not ok:
            series.append(None); continue
        bias, _ = mtf.bias_from_regimes(regimes)
        j5 = bisect.bisect_right(tfs["Min5"][0], t - 300) - 1
        m5_regime = tf_regimes["Min5"][j5] if j5 >= 0 else None
        scored = mtf.score_direction(fired_by_tf, bias, m5_regime)
        series.append({"scored": scored, "bias": bias, "atr_m5": m5_atr[j5] if j5 >= 0 else None})
    return series


def simulate(candles, series, cfg, client, i_from, i_to, threshold, use_bias_gate=True, use_min_sl=True):
    pnls = []
    pos = None
    cooldown_until = -1
    for i in range(i_from, i_to):
        o, h, l, c, _v = candles[i]
        if pos:
            direction, entry, sl, tp, ei, dist = pos
            exit_price = None
            if direction == "long":
                if l <= sl:
                    exit_price = sl
                elif h >= tp:
                    exit_price = tp
            else:
                if h >= sl:
                    exit_price = sl
                elif l <= tp:
                    exit_price = tp
            if exit_price is None and i - ei >= MAX_HOLD_MIN:
                exit_price = c
            if exit_price is not None:
                gross = (exit_price - entry) / dist if direction == "long" else (entry - exit_price) / dist
                cost_r = (entry * (FEE_SIDE + SLIP_SIDE) + exit_price * (FEE_SIDE + SLIP_SIDE)) / dist
                pnls.append(gross - cost_r)
                pos = None
                cooldown_until = i + 5
            continue
        if i <= cooldown_until or i + 1 >= i_to or not series[i]:
            continue
        best = None
        for direction, sd in series[i]["scored"].items():
            if sd["score"] < threshold:
                continue
            if use_bias_gate and sd["bias_oppose"] >= 30:
                continue
            if best is None or sd["score"] > best[1]["score"]:
                best = (direction, sd)
        if not best:
            continue
        direction, sd = best
        entry = candles[i + 1][0]
        atr_v = series[i]["atr_m5"]
        if not atr_v:
            continue
        sl, tp = S._levels(client, "BT", direction, entry, atr_v, sd["sl_mult"], sd["tp_mult"], cfg.min_rr)
        if sl is None:
            continue
        if use_min_sl and abs(entry - sl) / entry * 10000 < cfg.min_sl_bps:
            continue
        pos = (direction, entry, sl, tp, i + 1, abs(entry - sl))
    return pnls


def metrics(pnls):
    if not pnls:
        return {"n": 0, "win": 0, "pf": 0, "netR": 0, "dd": 0, "ret": 0}
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else 99.0
    eq = peak = 1000.0
    dd = 0.0
    for p in pnls:
        eq *= (1 + p * RISK_PCT / 100)
        peak = max(peak, eq)
        dd = max(dd, (peak - eq) / peak * 100)
    return {"n": len(pnls), "win": round(100 * len(wins) / len(pnls), 1),
            "pf": round(pf, 2), "netR": round(sum(pnls), 1), "dd": round(dd, 1),
            "ret": round((eq / 1000 - 1) * 100, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--symbols", default="BTC_USDT,ETH_USDT,SOL_USDT")
    args = ap.parse_args()
    cfg, client = Cfg(), Client()
    names = list(LIB.REGISTRY)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    data = {}
    for sym in symbols:
        ts, candles = fetch_m1(sym, args.days)
        print(f"{sym}: {len(candles)} nến M1 ({args.days} ngày) — đang tính điểm...")
        series = build_score_series(ts, candles, cfg, client, names)
        data[sym] = (candles, series)
        scored_n = sum(1 for s in series if s and s["scored"])
        print(f"  {scored_n} phút có tín hiệu ứng viên")
    variants = [
        ("ngưỡng 60", 60, True, True), ("ngưỡng 65", 65, True, True),
        ("ngưỡng 70", 70, True, True), ("ngưỡng 75", 75, True, True),
        ("ngưỡng 80", 80, True, True),
        ("70 tắt bias-gate", 70, False, True), ("70 tắt min-SL", 70, True, False),
    ]
    print(f"\n{'Biến thể':<20} {'Lệnh':>5} {'Win%':>6} {'PF':>6} {'NetR':>8} {'DD%':>6} | {'PF test':>7} {'NetR test':>9}")
    results = {}
    for label, th, ub, um in variants:
        tr, te = [], []
        for sym, (candles, series) in data.items():
            split = int(len(candles) * 0.7)
            tr += simulate(candles, series, cfg, client, 1300, split, th, ub, um)
            te += simulate(candles, series, cfg, client, split, len(candles) - 1, th, ub, um)
        f, t = metrics(tr + te), metrics(te)
        results[label] = {"full": f, "test": t}
        print(f"{label:<20} {f['n']:>5} {f['win']:>5.1f}% {f['pf']:>6.2f} {f['netR']:>8.1f} {f['dd']:>6.1f} | {t['pf']:>7.2f} {t['netR']:>9.1f}")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_mtf_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"generated": time.strftime("%Y-%m-%d %H:%M"), "days": args.days,
                   "symbols": symbols, "variants": results}, f, ensure_ascii=False, indent=1)
    print(f"\nĐã ghi {out}")


if __name__ == "__main__":
    main()
