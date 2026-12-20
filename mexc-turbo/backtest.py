# -*- coding: utf-8 -*-
"""
Backtest MEXC TURBO v2 — dữ liệu nến thật từ API công khai MEXC (không cần key).

Cách chạy:
    python backtest.py                 # BTC/ETH/SOL, Min5, 45 ngày
    python backtest.py --days 90 --tf Min15 --symbols BTC_USDT

Mô phỏng trung thực:
  - Tín hiệu tính trên nến ĐÃ ĐÓNG i, vào lệnh ở giá MỞ của nến i+1.
  - SL/TP kiểm tra theo high/low từng nến; nếu cả hai cùng chạm trong 1 nến
    -> tính SL trước (bi quan).
  - Phí taker 0.02%/chiều + trượt giá 0.01%/chiều.
  - Tối đa 1 vị thế/cặp, giữ tối đa MAX_HOLD nến rồi đóng theo giá đóng.
  - Kết quả tính theo R (1R = khoảng cách SL), vốn rủi ro 1%/lệnh.
  - Chia dữ liệu 70% đầu (train) / 30% cuối (test) để kiểm tra ổn định.
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as S  # noqa: E402

FEE_SIDE = 0.0002       # taker 0.02%
SLIP_SIDE = 0.0001      # trượt giá 0.01%
MAX_HOLD = 48           # nến
RISK_PCT = 1.0
TF_SEC = {"Min1": 60, "Min5": 300, "Min15": 900, "Min30": 1800, "Min60": 3600}


class FakeCfg:
    sl_atr = 1.5
    tp_atr = 2.4
    min_rr = 1.3
    min_agree = 2
    confirm_window_min = 15
    single_strong = 82.0
    timeframe = "Min5"
    strategies = list(S.ALL_STRATEGIES)


class FakeClient:
    @staticmethod
    def round_price(symbol, price):
        return round(float(price), 8)


def fetch_klines(symbol, tf, days):
    """Tải nến MEXC futures theo từng đoạn <=2000 nến."""
    end = int(time.time())
    start = end - days * 86400
    step = TF_SEC[tf] * 1990
    rows = {}
    cur = start
    while cur < end:
        seg_end = min(end, cur + step)
        url = (f"https://contract.mexc.com/api/v1/contract/kline/{symbol}"
               f"?interval={tf}&start={cur}&end={seg_end}")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)["data"]
        for j, t in enumerate(data["time"]):
            rows[int(t)] = (float(data["open"][j]), float(data["high"][j]),
                            float(data["low"][j]), float(data["close"][j]),
                            float(data["vol"][j]))
        cur = seg_end
        time.sleep(0.15)
    ts = sorted(rows)
    return ts, [rows[t] for t in ts]


def build_all(candles):
    """Tính chỉ báo 1 lần trên toàn bộ chuỗi (mọi chỉ báo đều nhân quả — không nhìn tương lai)."""
    c = [x[3] for x in candles]
    h = [x[1] for x in candles]
    l = [x[2] for x in candles]
    v = [x[4] for x in candles]
    adx_v, pdi, mdi = S.adx(h, l, c, 14)
    m_line, _s, m_hist = S.macd(c)
    st_trend, _l = S.supertrend(h, l, c, 10, 3.0)
    sk, sdv = S.stochastic(h, l, c, 14, 3)
    sma20 = S.sma(c, 20); sd20 = S.stdev(c, 20)
    bw = [(4 * sd20[j] / sma20[j]) if (sd20[j] is not None and sma20[j]) else None
          for j in range(len(c))]
    ind = {"c": c, "e9": S.ema(c, 9), "e21": S.ema(c, 21), "e50": S.ema(c, 50),
           "rsi": S.rsi(c, 14), "atr": S.atr(h, l, c, 14), "vsma": S.sma(v, 20),
           "sma20": sma20, "sd20": sd20, "bw": bw, "adx": adx_v,
           "pdi": pdi, "mdi": mdi, "macd": m_line, "macd_hist": m_hist,
           "supertrend": st_trend, "stoch_k": sk, "stoch_d": sdv}
    return c, h, l, v, ind


def build_ctx(pre, i, cfg, client):
    c, h, l, v, ind = pre
    regime = S.detect_regime(ind, i)
    return {"c": c, "h": h, "l": l, "v": v, "i": i, "symbol": "BT",
            "ind": ind, "client": client, "cfg": cfg, "regime": regime}


def simulate(candles, pre, mode, cfg, client, i_from, i_to):
    """
    mode: tên chiến lược đơn lẻ, hoặc 'combined' (đồng thuận + điểm mạnh).
    Trả về list pnl_R từng lệnh.
    """
    pnls = []
    pos = None          # (direction, entry, sl, tp, entry_i, risk_dist)
    cooldown_until = -1
    votes = {}          # direction -> {name: (i, sl_m, tp_m, score)}
    window = int(cfg.confirm_window_min * 60 / TF_SEC[cfg.timeframe])
    for i in range(i_from, i_to):
        o, h, l, c, _v = candles[i]
        # --- quản lý vị thế đang mở ---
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
            if exit_price is None and i - ei >= MAX_HOLD:
                exit_price = c
            if exit_price is not None:
                gross = (exit_price - entry) / dist if direction == "long" else (entry - exit_price) / dist
                cost_r = (entry * (FEE_SIDE + SLIP_SIDE) + exit_price * (FEE_SIDE + SLIP_SIDE)) / dist
                pnls.append(gross - cost_r)
                pos = None
                cooldown_until = i + 3
            continue
        if i <= cooldown_until or i + 1 >= i_to:
            continue
        ctx = build_ctx(pre, i, cfg, client)
        if ctx["regime"]["name"] in ("VOLATILE", "UNKNOWN"):
            continue
        fired = []
        for name in cfg.strategies:
            direction, sl_m, tp_m, _d, score = S.IMPLS[name](ctx)
            if direction:
                fired.append((name, direction, sl_m, tp_m, score))
        chosen = None
        if mode == "combined":
            for name, direction, sl_m, tp_m, score in fired:
                box = votes.setdefault(direction, {})
                box[name] = (i, sl_m, tp_m, score)
                for k in [k for k, v in box.items() if i - v[0] > window]:
                    box.pop(k, None)
                if len(box) >= cfg.min_agree or score >= cfg.single_strong:
                    sl_mult = max(v[1] for v in box.values())
                    tot = sum(v[3] for v in box.values()) or 1
                    tp_mult = sum(v[2] * v[3] for v in box.values()) / tot
                    chosen = (direction, sl_mult, tp_mult)
                    votes[direction] = {}
                    break
        else:
            for name, direction, sl_m, tp_m, score in fired:
                if name == mode:
                    chosen = (direction, sl_m, tp_m)
                    break
        if not chosen:
            continue
        direction, sl_m, tp_m = chosen
        atr_v = ctx["ind"]["atr"][i]
        entry = candles[i + 1][0]                      # mở nến sau
        sl, tp = S._levels(client, "BT", direction, entry, atr_v, sl_m, tp_m, cfg.min_rr)
        if sl is None:
            continue
        pos = (direction, entry, sl, tp, i + 1, abs(entry - sl))
    return pnls


def metrics(pnls):
    if not pnls:
        return {"n": 0, "win": 0, "pf": 0, "netR": 0, "avgR": 0, "dd": 0, "ret": 0}
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else float("inf")
    eq = peak = 1000.0
    dd = 0.0
    for p in pnls:
        eq *= (1 + p * RISK_PCT / 100)
        peak = max(peak, eq)
        dd = max(dd, (peak - eq) / peak * 100)
    return {"n": len(pnls), "win": 100 * len(wins) / len(pnls), "pf": pf,
            "netR": sum(pnls), "avgR": sum(pnls) / len(pnls), "dd": dd,
            "ret": (eq / 1000 - 1) * 100}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=45)
    ap.add_argument("--tf", default="Min5")
    ap.add_argument("--symbols", default="BTC_USDT,ETH_USDT,SOL_USDT")
    args = ap.parse_args()
    cfg = FakeCfg()
    cfg.timeframe = args.tf
    client = FakeClient()
    modes = list(S.ALL_STRATEGIES) + ["combined"]
    agg = {m: {"train": [], "test": []} for m in modes}
    for sym in [s.strip() for s in args.symbols.split(",") if s.strip()]:
        ts, candles = fetch_klines(sym, args.tf, args.days)
        print(f"{sym}: {len(candles)} nến {args.tf} ({args.days} ngày)")
        split = int(len(candles) * 0.7)
        pre = build_all(candles)
        for m in modes:
            agg[m]["train"] += simulate(candles, pre, m, cfg, client, 120, split)
            agg[m]["test"] += simulate(candles, pre, m, cfg, client, split, len(candles) - 1)
    print(f"\n{'Chiến lược':<12} {'Lệnh':>5} {'Win%':>6} {'PF':>6} {'NetR':>8} {'AvgR':>7} {'MaxDD%':>7} {'Ret%':>8} | TEST: {'Lệnh':>5} {'PF':>6} {'NetR':>8}")
    print("-" * 110)
    rows = []
    for m in modes:
        tr = metrics(agg[m]["train"]); te = metrics(agg[m]["test"])
        full = metrics(agg[m]["train"] + agg[m]["test"])
        rows.append((m, full, tr, te))
    for m, f, tr, te in sorted(rows, key=lambda x: -x[1]["netR"]):
        pf = "inf" if math.isinf(f["pf"]) else f"{f['pf']:.2f}"
        pft = "inf" if math.isinf(te["pf"]) else f"{te['pf']:.2f}"
        print(f"{m:<12} {f['n']:>5} {f['win']:>5.1f}% {pf:>6} {f['netR']:>8.1f} {f['avgR']:>7.3f} "
              f"{f['dd']:>6.1f}% {f['ret']:>7.1f}% | {te['n']:>5} {pft:>6} {te['netR']:>8.1f}")
    print("\nLưu ý: PF>1.2 và NetR dương ở cả train lẫn test mới đáng tin. "
          "Kết quả quá khứ không đảm bảo tương lai.")


if __name__ == "__main__":
    main()
