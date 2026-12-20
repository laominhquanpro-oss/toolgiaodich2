# -*- coding: utf-8 -*-
"""Test v5.1: A/B thoát lệnh trong sổ bóng, tay bóng elite Min60, ghi nến M1."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mtf
import strategy as S
from shadow import ShadowBook
from elite_shadow import EliteShadow, ELITE

fails = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


class Cfg:
    sl_atr = 1.5; tp_atr = 2.4; min_rr = 1.3; min_agree = 2
    confirm_window_min = 15; single_strong = 82.0; timeframe = "Min60"
    strategies = ["all"]; mtf_mode = True; score_threshold = 70.0; min_sl_bps = 15.0


class Client:
    @staticmethod
    def round_price(symbol, price):
        return round(float(price), 8)


# ---- 1) A/B thoát lệnh: lệnh long chạm 1.5R rồi quay về hòa vốn ----
with tempfile.TemporaryDirectory() as d:
    sh = ShadowBook(base_dir=d, slot_mode="band")
    sd = {"score": 72.0, "families": ["trend"], "bias_oppose": 0.0,
          "sl_mult": 1.0, "tp_mult": 2.0, "names": ["x"], "strat": 70,
          "breadth": 50, "bias_c": 50, "regime_c": 50}
    sh.observe("BTC_USDT", "long", sd, signal_ts=1000, atr_m5=1.0,
               bias=50, m60_dir="long", regime="TREND_UP")
    sh.on_candle("BTC_USDT", 1060, 100.0, 100.4, 99.8, 100.2)   # khớp entry 100, SL 98, TP 104
    sh.on_candle("BTC_USDT", 1120, 100.2, 103.2, 100.0, 103.0)  # chạm +1.5R (103) -> partial kích hoạt
    sh.on_candle("BTC_USDT", 1180, 103.0, 103.1, 99.9, 100.1)   # quay về entry -> remainder BE; fixed vẫn mở
    sh.on_candle("BTC_USDT", 1240, 100.1, 100.2, 97.9, 98.0)    # fixed chạm SL 98
    rows = sh.load_closed()
    check("A/B: có 1 lệnh đóng", len(rows) == 1)
    if rows:
        r = rows[0]
        check("A/B: fixed thua ~-1R", r["r"] < -0.9)
        check("A/B: partial kích hoạt", r["r_partial"] is not None)
        check("A/B: partial tốt hơn fixed (chốt 50% tại 1.5R, còn lại BE)",
              r["r_partial"] is not None and r["r_partial"] > 0.5)
    st = sh.stats()
    check("A/B: exit_compare có số", st["exit_compare"]["n_triggered"] == 1
          and st["exit_compare"]["delta_exp"] > 0)

# ---- 2) Tay bóng elite: xu hướng tăng Min60 -> pending -> khớp -> TP ----
with tempfile.TemporaryDirectory() as d:
    es = EliteShadow(base_dir=d)
    ts, candles = [], []
    t0 = 1_700_000_000 - (1_700_000_000 % 3600)
    # đi ngang dài rồi bứt phá tăng: các chiến lược cross/breakout elite phải bắn
    for i in range(260):
        c = 100.0 + (0.05 if i % 2 else -0.05)
        candles.append((100.0, 100.3, 99.7, c, 1000.0))
        ts.append(t0 + i * 3600)
    price = 100.0
    for i in range(15):  # nhịp giảm để EMA12 tụt dưới EMA26
        o = price
        c = price * 0.995
        candles.append((o, o * 1.001, c * 0.999, c, 1500.0))
        ts.append(t0 + (260 + i) * 3600)
        price = c
    for i in range(25):  # bứt phá tăng: cross + breakout cùng bắn
        o = price
        c = price * 1.012
        candles.append((o, c * 1.001, o * 0.999, c, 3000.0))
        ts.append(t0 + (275 + i) * 3600)
        price = c
    ctx = mtf.tf_ctx(ts, candles, Cfg(), Client())
    pen = None
    now = None
    for k in range(260, 300):
        if k >= len(ts):
            break
        now = ts[k] + 3600
        pen = es.evaluate("BTC_USDT", ctx, now)
        if pen:
            break
    check("elite: bứt phá tạo pending long", pen is not None and pen["dir"] == "long")
    if pen:
        entry_ts = now + 60
        es.on_candle("BTC_USDT", entry_ts, price, price * 1.001, price * 0.999, price)
        check("elite: khớp lệnh ảo", "BTC_USDT" in es._open)
        pos = es._open.get("BTC_USDT")
        if pos:
            es.on_candle("BTC_USDT", entry_ts + 60, pos["entry"], pos["tp"] + 1, pos["entry"], pos["tp"])
            rows = es.load_closed()
            check("elite: đóng TP ghi R dương", len(rows) == 1 and rows[0]["r"] > 0)
    st = es.stats()
    check("elite: stats chạy được", "all" in st and "by_symbol" in st)
    check("elite: đủ 12 chiến lược", len(ELITE) == 12)

# ---- 3) Ghi nến M1: chống trùng sau restart ----
with tempfile.TemporaryDirectory() as d:
    sc = S.Scanner.__new__(S.Scanner)
    sc.cfg = Cfg()
    sc.cfg.candle_record = True
    sc._candle_last_ts = {}
    import strategy as _S
    orig_dir = os.path.dirname(os.path.abspath(_S.__file__))
    # ghi vào thư mục tạm bằng cách đổi __file__ tạm thời
    _S.__file__ = os.path.join(d, "strategy.py")
    try:
        sc._record_candle("BTC_USDT", 1000, 1, 2, 0.5, 1.5)
        sc._record_candle("BTC_USDT", 1000, 1, 2, 0.5, 1.5)  # trùng
        sc._record_candle("BTC_USDT", 1060, 1.5, 2, 1, 1.8)
        sc2 = S.Scanner.__new__(S.Scanner)
        sc2.cfg = sc.cfg
        sc2._candle_last_ts = {}
        sc2._record_candle("BTC_USDT", 1060, 1.5, 2, 1, 1.8)  # trùng sau restart
        sc2._record_candle("BTC_USDT", 1120, 1.8, 2.1, 1.7, 2.0)
        import glob as _glob
        _files = _glob.glob(os.path.join(d, "candles", "BTC_USDT_m1_*.jsonl"))
        check("nến M1: file theo tháng", len(_files) == 1)
        p = _files[0]
        lines = open(p).read().strip().splitlines()
        check("nến M1: ghi 3 nến, chống trùng cả sau restart", len(lines) == 3)
        check("nến M1: định dạng [ts,o,h,l,c]", json.loads(lines[0]) == [1000, 1, 2, 0.5, 1.5])
    finally:
        _S.__file__ = os.path.join(orig_dir, "strategy.py")

print(f"\n{'TẤT CẢ PASS' if not fails else 'FAIL: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
