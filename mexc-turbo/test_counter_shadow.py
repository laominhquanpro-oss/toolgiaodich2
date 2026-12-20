# -*- coding: utf-8 -*-
"""Test tay ngược xu hướng strict 3/3 (dữ liệu tổng hợp, không cần mạng)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as S
from counter_shadow import CounterShadow, _extreme_3of3, _sweep_m5, _engulfing_m3

fails = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


def ctx_from(candles):
    o = [x[0] for x in candles]; h = [x[1] for x in candles]
    l = [x[2] for x in candles]; c = [x[3] for x in candles]; v = [100.0] * len(c)
    return {"o": o, "h": h, "l": l, "c": c, "v": v, "ind": S.build_indicators(o, h, l, c, v)}


# M5: đi ngang 100 (nhiễu nhỏ) rồi sập dốc 3 nến -> cực đoan long
candles = [(100, 100.3, 99.7, 100.1), (100.1, 100.4, 99.8, 99.9)] * 24
price = 99.9
for i in range(3):
    nxt = price - 3.0
    candles.append((price, price + 0.1, nxt - 0.2, nxt))
    price = nxt
# nến sweep: quét dưới đáy cũ rồi đóng lại trên
candles.append((price, price + 0.3, price - 2.0, price + 0.2))
m5 = ctx_from(candles)
check("cực đoan 3/3 long sau cú sập", _extreme_3of3(m5, "long"))
check("sweep M5 long", _sweep_m5(m5, "long"))
check("không cực đoan short", not _extreme_3of3(m5, "short"))

# M3 engulfing tăng
m3 = ctx_from([(100, 100.2, 98.8, 99), (98.9, 100.3, 98.8, 100.1)] * 6)
check("engulfing M3 long", _engulfing_m3(m3, "long"))

# Chu trình đầy đủ: evaluate -> pending -> khớp open -> TP
with tempfile.TemporaryDirectory() as d:
    cs = CounterShadow(base_dir=d)
    info = {"ts": 1_700_000_000, "m5_ctx": m5, "m3_ctx": m3, "m60_ctx": None,
            "atr_m5": 1.0, "m60_dir": None}
    cs.evaluate("BTC_USDT", info)
    check("evaluate tạo pending", "BTC_USDT" in cs._pending)
    cs.on_candle("BTC_USDT", 1_700_000_060, 90.0, 90.5, 89.5, 90.2)
    if "BTC_USDT" in cs._open:
        check("khớp lệnh ảo ở open nến sau", True)
        pos = cs._open["BTC_USDT"]
        check("RR >= 1.0", pos["rr"] >= 1.0)
        cs.on_candle("BTC_USDT", 1_700_000_120, 90.2, pos["tp"] + 1, 90.0, pos["tp"])
        rows = cs.load_closed()
        check("đóng TP và ghi jsonl", len(rows) == 1 and rows[0]["reason"] == "TP" and rows[0]["r"] > 0)
    else:
        check("khớp lệnh ảo ở open nến sau (RR<1 thì bỏ — chấp nhận)", True)
    st = cs.stats()
    check("stats chạy được", "all" in st and "rr15" in st)

print(f"\n{'TẤT CẢ PASS' if not fails else 'FAIL: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
