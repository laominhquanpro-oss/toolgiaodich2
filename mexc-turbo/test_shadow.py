# -*- coding: utf-8 -*-
"""Test tổng hợp cho shadow.py — chạy: python test_shadow.py

Mọi kỳ vọng R đều tính tay từ công thức: dist = sl_mult×2×ATR,
cost_r = (entry+exit)×0,0003/dist. Với sl_mult=0,75, tp_mult=1,2, ATR=10,
entry=1000: dist=15, TP cách 24 (RR 1,6).
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shadow
from shadow import ShadowBook, band_of, sleeve_of

PASS = []


def check(name, cond, extra=""):
    assert cond, f"FAIL: {name} {extra}"
    PASS.append(name)
    print(f"  PASS {name}" + (f" — {extra}" if extra else ""))


class Cfg:
    sl_scale = 2.0
    tp_scale = 2.0
    min_rr = 1.3
    min_sl_bps = 15.0
    score_threshold = 70.0


def sd(score, families, bias_oppose=0.0):
    return {"score": score, "strat": 70.0, "breadth": 50.0, "bias_c": 30.0,
            "regime_c": 60.0, "families": families,
            "names": [f"x@{f}" for f in families],
            "sl_mult": 0.75, "tp_mult": 1.2, "bias_oppose": bias_oppose}


def fresh_book():
    d = tempfile.mkdtemp(prefix="shadow_test_")
    return ShadowBook(base_dir=d, cfg=Cfg()), d


print("== đơn vị: band / sleeve ==")
check("band 60", band_of(60.0) == "60-64.9")
check("band 64.9", band_of(64.9) == "60-64.9")
check("band 65", band_of(65.0) == "65-69.9")
check("band 69.9", band_of(69.9) == "65-69.9")
check("band 70", band_of(70.0) == "70+")
check("sleeve trend", sleeve_of(["trend", "pullback"]) == "trend")
check("sleeve counter", sleeve_of(["meanrev", "divergence"]) == "counter")
check("sleeve mixed (1-1)", sleeve_of(["trend", "meanrev"]) == "mixed")
check("sleeve mixed (trung tính)", sleeve_of(["stat", "session"]) == "mixed")
check("sleeve trend 2/3", sleeve_of(["trend", "breakout", "news"]) == "trend")

print("== T1: khớp TP, đúng R sau phí, chống trùng, cooldown ==")
book, d1 = fresh_book()
st = book.observe("BTC_USDT", "long", sd(67.4, ["trend", "pullback"]),
                  signal_ts=0, atr_m5=10.0, bias=32.0, m60_dir="long", regime="TREND_UP")
check("observe -> pending", st == "pending", st)
check("observe điểm <60 bị bỏ",
      book.observe("ETH_USDT", "long", sd(59.9, ["trend"]),
                   signal_ts=0, atr_m5=10.0) == "ignored:score")
closed = book.on_candle("BTC_USDT", 60, 1000, 1005, 995, 1002)
check("nến khớp chưa đóng", closed == [])
op = book.open_positions()["open"]
check("đã khớp entry=1000 sl=985 tp=1024",
      len(op) == 1 and op[0]["entry"] == 1000 and op[0]["sl"] == 985 and op[0]["tp"] == 1024)
check("dist_bps=150, min_sl_ok, gate_pass",
      op[0]["dist_bps"] == 150.0 and op[0]["min_sl_ok"] and op[0]["gate_pass"])
check("would_be_live=False (điểm 67,4 <70)", op[0]["would_be_live"] is False)
check("observe trùng khi đang mở -> ignored:open",
      book.observe("BTC_USDT", "long", sd(68.0, ["trend"]),
                   signal_ts=60, atr_m5=10.0, m60_dir="long") == "ignored:open")
check("short cùng cặp vẫn mở được (song song 2 hướng)",
      book.observe("BTC_USDT", "short", sd(66.0, ["meanrev"]),
                   signal_ts=60, atr_m5=10.0, m60_dir="short") == "pending")
closed = book.on_candle("BTC_USDT", 120, 1002, 1025, 1000, 1024)
# long chạm TP; short chờ khớp ở open 1002 (sl=1017) rồi bị h=1025 quét SL ngay nến khớp
check("nến 120 đóng 2 lệnh: long TP + short SL",
      len(closed) == 2
      and {c["dir"]: c["reason"] for c in closed} == {"long": "TP", "short": "SL"},
      str([(c["dir"], c["reason"]) for c in closed]))
r = [c for c in closed if c["dir"] == "long"][0]
rs = [c for c in closed if c["dir"] == "short"][0]
# short: gross=(1002-1017)/15=-1 ; cost=(1002+1017)*0,0003/15=0,04038 ; r=-1,0404
check("R short SL ngay nến khớp đúng", abs(rs["r"] - (-1.0404)) < 1e-9, f"r={rs['r']}")
# gross = 24/15 = 1,6 ; cost = (1000+1024)*0,0003/15 = 0,04048 ; r = 1,5595
check("R TP đúng sau phí", abs(r["r"] - 1.5595) < 1e-9, f"r={r['r']} gross={r['gross_r']} cost={r['cost_r']}")
check("band/sleeve đúng", r["band"] == "65-69.9" and r["sleeve"] == "trend")
check("bars_held=2", r["bars_held"] == 2)
check("cooldown: observe ở +60s bị chặn",
      book.observe("BTC_USDT", "long", sd(68.0, ["trend"]),
                   signal_ts=180, atr_m5=10.0, m60_dir="long") == "ignored:cooldown")
check("cooldown: observe ở +900s (3 nến M5) được phép",
      book.observe("BTC_USDT", "long", sd(68.0, ["trend"]),
                   signal_ts=1020, atr_m5=10.0, m60_dir="long") == "pending")
check("nến trùng thời gian bị bỏ qua", book.on_candle("BTC_USDT", 120, 1, 1, 1, 1) == [])
check("jsonl có 2 dòng đóng", len(book.load_closed()) == 2)
shutil.rmtree(d1)

print("== T2: SL thắng khi nến chạm cả SL lẫn TP (bi quan) ==")
book, d2 = fresh_book()
book.observe("BTC_USDT", "short", sd(72.0, ["meanrev", "divergence"]),
             signal_ts=0, atr_m5=10.0, bias=-40.0, m60_dir="short", regime="TREND_DOWN")
closed = book.on_candle("BTC_USDT", 60, 1000, 1016, 975, 990)
# short: sl=1015 tp=976; h=1016 chạm SL, l=975 cũng chạm TP -> phải tính SL
check("đóng SL (không phải TP)", len(closed) == 1 and closed[0]["reason"] == "SL")
# gross = (1000-1015)/15 = -1 ; cost = (1000+1015)*0,0003/15 = 0,0403 ; r = -1,0403
check("R SL đúng sau phí", abs(closed[0]["r"] - (-1.0403)) < 1e-9, f"r={closed[0]['r']}")
check("band 70+, sleeve counter, would_be_live=True",
      closed[0]["band"] == "70+" and closed[0]["sleeve"] == "counter"
      and closed[0]["would_be_live"] is True)
shutil.rmtree(d2)

print("== T3: hết hạn sau 240 phút (48 nến M5) ==")
book, d3 = fresh_book()
book.observe("SOL_USDT", "long", sd(61.0, ["stat"]),
             signal_ts=0, atr_m5=10.0, m60_dir="long")
closed_at = None
for ts in range(60, 60 * 242, 60):
    out = book.on_candle("SOL_USDT", ts, 1000, 1000, 1000, 1000)
    if out:
        closed_at = (ts, out[0])
        break
check("đóng TIME đúng ts=14460 (240 phút sau khớp)",
      closed_at is not None and closed_at[0] == 14460 and closed_at[1]["reason"] == "TIME",
      str(closed_at[0]) if closed_at else "không đóng")
# gross 0 ; cost = 2000*0,0003/15 = 0,04 ; r = -0,04
check("R TIME = -phí", abs(closed_at[1]["r"] - (-0.04)) < 1e-9, f"r={closed_at[1]['r']}")
check("bars_held=241", closed_at[1]["bars_held"] == 241)
shutil.rmtree(d3)

print("== T4: restart khôi phục vị thế mở + chờ khớp + cooldown ==")
book, d4 = fresh_book()
book.observe("BTC_USDT", "long", sd(68.5, ["trend"]),
             signal_ts=0, atr_m5=10.0, m60_dir="long")
book.on_candle("BTC_USDT", 60, 1000, 1005, 995, 1002)
book.observe("ETH_USDT", "short", sd(66.0, ["meanrev"]),
             signal_ts=60, atr_m5=10.0, m60_dir="short")
book2 = ShadowBook(base_dir=d4, cfg=Cfg())  # mô phỏng restart
pos = book2.open_positions()
check("restart: còn 1 mở + 1 chờ khớp",
      len(pos["open"]) == 1 and len(pos["pending"]) == 1)
check("restart: entry giữ nguyên 1000", pos["open"][0]["entry"] == 1000)
closed = book2.on_candle("BTC_USDT", 120, 1002, 1025, 1000, 1024)
check("restart: đóng TP được", len(closed) == 1 and closed[0]["reason"] == "TP")
book3 = ShadowBook(base_dir=d4, cfg=Cfg())
check("restart: cooldown còn hiệu lực",
      book3.observe("BTC_USDT", "long", sd(68.0, ["trend"]),
                    signal_ts=180, atr_m5=10.0, m60_dir="long") == "ignored:cooldown")
closed = book3.on_candle("ETH_USDT", 120, 1000, 1005, 995, 1002)
pos = book3.open_positions()
check("restart: lệnh chờ khớp được ở nến sau",
      len(pos["open"]) == 1 and pos["open"][0]["symbol"] == "ETH_USDT")
check("jsonl tích lũy qua restart", len(book3.load_closed()) == 1)
shutil.rmtree(d4)

print("== T5: SL quá hẹp -> min_sl_ok=False, verdict loại khỏi tập đủ cổng ==")
book, d5 = fresh_book()
book.observe("BTC_USDT", "long", sd(75.0, ["trend"]),
             signal_ts=0, atr_m5=0.5, m60_dir="long")
closed = book.on_candle("BTC_USDT", 60, 1000, 1002, 999.5, 1001.5)
# dist = 1,5*0,5 = 0,75 -> 7,5bps < 15 ; tp = 1001,2 ; gross 1,6 ; cost 0,80048
check("đóng TP lệnh SL hẹp", len(closed) == 1 and closed[0]["reason"] == "TP")
check("min_sl_ok=False, would_be_live=False",
      closed[0]["min_sl_ok"] is False and closed[0]["would_be_live"] is False)
check("R đúng (phí ăn 0,80R)", abs(closed[0]["r"] - 0.7995) < 1e-9, f"r={closed[0]['r']}")
st = book.stats()
check("by_band 70+ n=1 nhưng by_band_gated n=0",
      st["by_band"]["70+"]["n"] == 1 and st["by_band_gated"]["70+"]["n"] == 0)
shutil.rmtree(d5)

print("== T6: stats / verdict / trọng số thích ứng trên dữ liệu chế sẵn ==")
book, d6 = fresh_book()


def mkrow(band, r, families, i):
    return {"band": band, "r": r, "families": families, "sleeve": sleeve_of(families),
            "symbol": "BTC_USDT", "gate_pass": True, "min_sl_ok": True,
            "ts_close": 100000 + i * 60}


rows = []
# lớp 65-69.9: 30 thắng +1,0 / 20 thua -0,5 -> PF 3,0 ; avgR 0,4
for i in range(50):
    rows.append(mkrow("65-69.9", 1.0 if i % 5 in (0, 1, 2) else -0.5,
                      ["trend", "pullback"], i))
# lớp 70+: 20 thắng +1,0 / 30 thua -0,5 -> PF 1,33 ; avgR 0,1
for i in range(50):
    rows.append(mkrow("70+", 1.0 if i % 5 in (0, 1) else -0.5,
                      ["trend", "news"], 100 + i))
st = book.stats(rows=rows)
check("stats lớp 65: PF 3,0 avgR 0,4 netR 20",
      st["by_band_gated"]["65-69.9"]["pf"] == 3.0
      and st["by_band_gated"]["65-69.9"]["avg_r"] == 0.4
      and st["by_band_gated"]["65-69.9"]["net_r"] == 20.0)
check("stats lớp 70: PF 1,33 avgR 0,1",
      st["by_band_gated"]["70+"]["pf"] == 1.33
      and st["by_band_gated"]["70+"]["avg_r"] == 0.1)
check("stats theo họ: pullback n=50, news n=50, trend n=100",
      st["by_family"]["pullback"]["n"] == 50 and st["by_family"]["news"]["n"] == 50
      and st["by_family"]["trend"]["n"] == 100)
v = book.verdict(rows=rows)
check("verdict ready khi đủ 50/50", v["ready"] is True)
check("verdict gợi ý hạ ngưỡng 65", "HẠ NGƯỠNG XUỐNG 65" in v["suggestion"], v["suggestion"][:60])
check("verdict chênh avgR = 0,3", v["avg_r_diff"] == 0.3)
v2 = book.verdict(rows=rows[:30])
check("verdict chưa đủ: thiếu 20 và 50",
      v2["ready"] is False and v2["missing"] == {"65-69.9": 20, "70+": 50})
aw = book.adaptive_weights(rows=rows)
# overall avgR = 0,25 ; pullback: 1+(0,4-0,25)*0,5*50/70 = 1,054 ; news: 1+(0,1-0,25)*0,5*50/70 = 0,946
check("trọng số pullback = 1,054", abs(aw["weights"]["pullback"]["w"] - 1.054) < 1e-9,
      str(aw["weights"]["pullback"]))
check("trọng số news = 0,946", abs(aw["weights"]["news"]["w"] - 0.946) < 1e-9,
      str(aw["weights"]["news"]))
check("trọng số trend = 1,0 (avgR = chung)", aw["weights"]["trend"]["w"] == 1.0)
check("họ chưa đủ 20 lệnh giữ w=1,0", aw["weights"]["stat"]["w"] == 1.0
      and aw["weights"]["stat"]["n"] == 0)
# kẹp trần 1,3: họ breakout 20 lệnh avgR 5,0
rows2 = [mkrow("70+", 5.0, ["breakout"], i) for i in range(20)] + \
        [mkrow("70+", -0.1, ["trend"], 100 + i) for i in range(80)]
aw2 = book.adaptive_weights(rows=rows2)
check("trọng số bị kẹp trần 1,3", aw2["weights"]["breakout"]["w"] == 1.3,
      str(aw2["weights"]["breakout"]))
shutil.rmtree(d6)

print("== T7: slot_mode='band' cho mỗi vùng điểm một slot độc lập ==")
d7 = tempfile.mkdtemp(prefix="shadow_test_")
book = ShadowBook(base_dir=d7, cfg=Cfg(), slot_mode="band")
check("band-mode: mở 60-64.9 long",
      book.observe("BTC_USDT", "long", sd(62.0, ["trend"]),
                   signal_ts=0, atr_m5=10.0, m60_dir="long") == "pending")
book.on_candle("BTC_USDT", 60, 1000, 1005, 995, 1002)
check("band-mode: 65-69.9 cùng cặp+hướng vẫn mở được",
      book.observe("BTC_USDT", "long", sd(67.0, ["trend"]),
                   signal_ts=60, atr_m5=10.0, m60_dir="long") == "pending")
check("band-mode: trùng vùng 60-64.9 vẫn bị chặn",
      book.observe("BTC_USDT", "long", sd(63.0, ["trend"]),
                   signal_ts=60, atr_m5=10.0, m60_dir="long") == "ignored:open")
book.on_candle("BTC_USDT", 120, 1002, 1005, 1000, 1003)
pos = book.open_positions()
check("band-mode: 2 vị thế long song song khác vùng điểm",
      len(pos["open"]) == 2
      and {p["band"] for p in pos["open"]} == {"60-64.9", "65-69.9"})
book7 = ShadowBook(base_dir=d7, cfg=Cfg(), slot_mode="band")
check("band-mode: restart khôi phục đúng 2 slot",
      len(book7.open_positions()["open"]) == 2)
shutil.rmtree(d7)

print(f"\nTẤT CẢ {len(PASS)} KIỂM TRA ĐỀU PASS")
