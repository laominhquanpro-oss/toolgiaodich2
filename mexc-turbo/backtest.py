# -*- coding: utf-8 -*-
"""
Backtest MEXC TURBO v3 — 100 chiến lược trên dữ liệu nến thật MEXC (không cần key).

    python backtest.py                  # Min15 90 ngày + Min60 180 ngày, BTC/ETH/SOL
    python backtest.py --tf Min15 --days 90

Mô phỏng trung thực:
  - Tín hiệu tính trên nến ĐÃ ĐÓNG i, vào lệnh ở giá MỞ của nến i+1.
  - SL/TP theo high/low từng nến; chạm cả hai trong 1 nến -> tính SL trước.
  - Phí taker 0.02%/chiều + trượt giá 0.01%/chiều. Tối đa 1 vị thế/cặp.
  - Chia 70% train / 30% test. Bộ ELITE chọn theo train (PF≥1.1, ≥25 lệnh,
    test PF≥0.95, tối đa 3 chiến lược/họ) rồi kiểm chứng ở test.
Kết quả ghi vào backtest_results.json để dashboard hiển thị bảng xếp hạng.
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as S          # noqa: E402
import strategies_lib as LIB  # noqa: E402

FEE_SIDE = 0.0002
SLIP_SIDE = 0.0001
MAX_HOLD = 64
RISK_PCT = 1.0
TF_SEC = {"Min1": 60, "Min5": 300, "Min15": 900, "Min30": 1800, "Min60": 3600}


class FakeCfg:
    sl_atr = 1.5
    tp_atr = 2.4
    min_rr = 1.3
    min_agree = 2
    confirm_window_min = 15
    single_strong = 82.0
    timeframe = "Min15"
    strategies = ["all"]


class FakeClient:
    @staticmethod
    def round_price(symbol, price):
        return round(float(price), 8)


def fetch_klines(symbol, tf, days):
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


def precompute_signals(ts, candles, cfg, client):
    """Tính tín hiệu của cả 100 chiến lược cho từng nến (1 lượt duy nhất)."""
    o = [x[0] for x in candles]; h = [x[1] for x in candles]
    l = [x[2] for x in candles]; c = [x[3] for x in candles]; v = [x[4] for x in candles]
    ind = S.build_indicators(o, h, l, c, v)
    scanner = S.Scanner(cfg, client)
    signals = []   # per candle: list (name, family, dir, sl_m, tp_m, score)
    regimes = []
    for i in range(len(candles)):
        if i < 210:
            signals.append([]); regimes.append(None); continue
        regime = S.detect_regime(ind, i)
        regimes.append(regime)
        if regime["name"] in ("VOLATILE", "UNKNOWN"):
            signals.append([]); continue
        ctx = {"o": o, "c": c, "h": h, "l": l, "v": v, "times": ts, "i": i,
               "symbol": "BT", "ind": ind, "client": client, "cfg": cfg, "regime": regime}
        fired = []
        for name, family, direction, sl_m, tp_m, _d, score in scanner.evaluate(ctx):
            if direction:
                fired.append((name, family, direction, sl_m, tp_m, score))
        signals.append(fired)
    return signals, regimes, ind


def run_trades(candles, signals, regimes, ind, pick, cfg, client, i_from, i_to):
    """
    pick(fired, i) -> (direction, sl_mult, tp_mult) hoặc None.
    Trả về list pnl_R.
    """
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
            if exit_price is None and i - ei >= MAX_HOLD:
                exit_price = c
            if exit_price is not None:
                gross = (exit_price - entry) / dist if direction == "long" else (entry - exit_price) / dist
                cost_r = (entry * (FEE_SIDE + SLIP_SIDE) + exit_price * (FEE_SIDE + SLIP_SIDE)) / dist
                pnls.append(gross - cost_r)
                pos = None
                cooldown_until = i + 3
            continue
        if i <= cooldown_until or i + 1 >= i_to or not signals[i]:
            continue
        chosen = pick(signals[i], i)
        if not chosen:
            continue
        direction, sl_m, tp_m = chosen
        atr_v = ind["atr"][i]
        entry = candles[i + 1][0]
        sl, tp = S._levels(client, "BT", direction, entry, atr_v, sl_m, tp_m, cfg.min_rr)
        if sl is None:
            continue
        pos = (direction, entry, sl, tp, i + 1, abs(entry - sl))
    return pnls


def pick_single(name):
    def pick(fired, i):
        for n, f, d, sl_m, tp_m, s in fired:
            if n == name:
                return d, sl_m, tp_m
        return None
    return pick


def pick_consensus(allowed, regimes, cfg):
    """Đồng thuận theo họ: ≥min_agree họ hoặc 1 họ điểm ≥ single_strong (regime mạnh ≥50)."""
    def pick(fired, i):
        by_dir = {}
        for n, f, d, sl_m, tp_m, s in fired:
            if allowed is not None and n not in allowed:
                continue
            fam = by_dir.setdefault(d, {})
            if f not in fam or s > fam[f][2]:
                fam[f] = (sl_m, tp_m, s)
        for d, fam in by_dir.items():
            strong = max(v[2] for v in fam.values()) >= cfg.single_strong and \
                (regimes[i] or {}).get("strength", 0) >= 50
            if len(fam) >= cfg.min_agree or strong:
                sl_mult = max(v[0] for v in fam.values())
                tot = sum(v[2] for v in fam.values()) or 1
                tp_mult = sum(v[1] * v[2] for v in fam.values()) / tot
                return d, sl_mult, tp_mult
        return None
    return pick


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
    return {"n": len(pnls), "win": round(100 * len(wins) / len(pnls), 1),
            "pf": (round(pf, 2) if pf != float("inf") else 99.0),
            "netR": round(sum(pnls), 1), "avgR": round(sum(pnls) / len(pnls), 3),
            "dd": round(dd, 1), "ret": round((eq / 1000 - 1) * 100, 1)}


def run_tf(tf, days, symbols, cfg, client):
    cfg.timeframe = tf
    per = {name: {"train": [], "test": []} for name in LIB.REGISTRY}
    data = {}
    for sym in symbols:
        ts, candles = fetch_klines(sym, tf, days)
        print(f"{sym}: {len(candles)} nến {tf} ({days} ngày)")
        signals, regimes, ind = precompute_signals(ts, candles, cfg, client)
        data[sym] = (candles, signals, regimes, ind)
        split = int(len(candles) * 0.7)
        for name in LIB.REGISTRY:
            per[name]["train"] += run_trades(candles, signals, regimes, ind, pick_single(name), cfg, client, 210, split)
            per[name]["test"] += run_trades(candles, signals, regimes, ind, pick_single(name), cfg, client, split, len(candles) - 1)
    rows = []
    for name, d in per.items():
        tr, te = metrics(d["train"]), metrics(d["test"])
        full = metrics(d["train"] + d["test"])
        rows.append({"name": name, "family": LIB.REGISTRY[name]["family"],
                     "desc": LIB.REGISTRY[name]["desc"],
                     "train": tr, "test": te, "full": full})
    rows.sort(key=lambda r: -r["train"]["pf"] if r["train"]["n"] >= 10 else 0)
    # chọn elite theo train, kiểm chứng test
    elite, fam_count = [], {}
    for r in sorted(rows, key=lambda x: -x["train"]["pf"]):
        if r["train"]["pf"] >= 1.1 and r["train"]["n"] >= 25 and r["test"]["pf"] >= 0.95:
            if fam_count.get(r["family"], 0) >= 3:
                continue
            elite.append(r["name"])
            fam_count[r["family"]] = fam_count.get(r["family"], 0) + 1
        if len(elite) >= 12:
            break
    combos = {}
    for label, allowed in [("combined_all", None), ("combined_elite", set(elite))]:
        tr_all, te_all = [], []
        for sym, (candles, signals, regimes, ind) in data.items():
            split = int(len(candles) * 0.7)
            pick = pick_consensus(allowed, regimes, cfg)
            tr_all += run_trades(candles, signals, regimes, ind, pick, cfg, client, 210, split)
            te_all += run_trades(candles, signals, regimes, ind, pick, cfg, client, split, len(candles) - 1)
        combos[label] = {"train": metrics(tr_all), "test": metrics(te_all),
                         "full": metrics(tr_all + te_all)}
    return {"tf": tf, "days": days, "strategies": rows, "elite": elite, "combos": combos}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default="")
    ap.add_argument("--days", type=int, default=0)
    ap.add_argument("--symbols", default="BTC_USDT,ETH_USDT,SOL_USDT")
    args = ap.parse_args()
    cfg = FakeCfg()
    client = FakeClient()
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    plan = [(args.tf, args.days)] if args.tf else [("Min15", 90), ("Min60", 180)]
    results = {"generated": time.strftime("%Y-%m-%d %H:%M"), "symbols": symbols, "runs": []}
    for tf, days in plan:
        r = run_tf(tf, days or 90, symbols, cfg, client)
        results["runs"].append(r)
        print(f"\n===== {tf} ({days} ngày) — TOP 15 theo PF train =====")
        print(f"{'Chiến lược':<26} {'Họ':<11} {'Lệnh':>5} {'Win%':>6} {'PFtr':>6} {'NetRtr':>8} | {'PFte':>6} {'NetRte':>8}")
        for row in sorted(r["strategies"], key=lambda x: -x["train"]["pf"])[:15]:
            tr, te = row["train"], row["test"]
            print(f"{row['name']:<26} {row['family']:<11} {tr['n']:>5} {tr['win']:>5.1f}% {tr['pf']:>6.2f} {tr['netR']:>8.1f} | {te['pf']:>6.2f} {te['netR']:>8.1f}")
        print("ELITE:", ", ".join(r["elite"]) or "(không chiến lược nào đạt chuẩn)")
        for label, c in r["combos"].items():
            f, te = c["full"], c["test"]
            print(f"{label:<16} n={f['n']} win={f['win']}% PF={f['pf']} NetR={f['netR']} DD={f['dd']}% ret={f['ret']}% | test PF={te['pf']} NetR={te['netR']}")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    print(f"\nĐã ghi {out} (dashboard đọc file này để xếp hạng chiến lược).")


if __name__ == "__main__":
    main()
