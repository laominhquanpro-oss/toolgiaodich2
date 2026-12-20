# -*- coding: utf-8 -*-
"""
MEXC TURBO v4.2 — SỔ BÓNG (shadow book) cho vùng điểm 60–69.9.

Mục đích: lệnh paper thật chỉ vào khi điểm ≥ 70 (luật vận hành hiện tại).
Sổ bóng ghi MỌI tín hiệu điểm ≥ 60 thành vị thế ẢO — không đặt lệnh, không
chạm executor/risk — để sau ≥ 50 lệnh đóng ở mỗi lớp điểm, chốt ngưỡng 65
hay 70 bằng dữ liệu paper thật thay vì backtest 30 ngày.

Quy ước khớp backtest_mtf.py (để đối chiếu được với backtest):
  • Quyết định tại đóng nến M1 tín hiệu; vào lệnh ảo ở OPEN của nến M1 kế tiếp
    (không nhìn trước — giống simulate(): entry = candles[i+1][0]).
  • SL/TP = sl_mult/tp_mult × hệ số scale (mặc định ×2) × ATR(M5), ép RR ≥ min_rr
    — cùng công thức strategy._levels (chỉ khác: không làm tròn priceUnit,
    ảnh hưởng < 1 tick, ghi ở phần giới hạn của báo cáo).
  • Xét SL/TP theo từng nến M1 kể cả nến vào lệnh; cùng một nến chạm cả SL
    lẫn TP thì tính SL trước (bi quan — giống simulate()).
  • Hết hạn sau 240 phút giữ lệnh (= 48 nến M5 = MAX_HOLD_MIN của backtest),
    thoát ở giá đóng nến hết hạn.
  • Phí taker 0,02% + trượt giá 0,01% mỗi chiều, quy về R theo khoảng SL:
    cost_r = (entry + exit) × 0,0003 / dist.

Khác backtest (chủ đích, để đo ngưỡng điểm):
  • Sổ bóng cho phép long + short cùng cặp chạy song song và nhiều cặp cùng
    lúc (backtest chỉ 1 vị thế/cặp, chọn hướng điểm cao hơn).
  • Cooldown 15 phút (= 3 nến M5) sau khi đóng mới mở lại cùng cặp+hướng
    (backtest: 5 phút). Số liệu sổ bóng vì vậy KHÔNG trùng số backtest.

Cổng vào lệnh thật (xác nhận M60, bias khung lớn chống < 30, SL ≥ 15 bps)
được ghi thành cờ trên từng lệnh bóng (gate_pass / min_sl_ok) thay vì lọc bỏ:
verdict() so lớp 65–69.9 với lớp ≥70 trên tập "đủ cổng" — đúng tập mà tool
thật sẽ giao dịch nếu hạ ngưỡng — đồng thời dữ liệu thô vẫn còn để kiểm tra
chính các cổng đó có đáng giữ hay không.

Lưu trữ cạnh code (cùng thư mục với file này):
  • shadow.jsonl    — mỗi lệnh bóng ĐÃ ĐÓNG một dòng JSON (append).
  • shadow_open.json — snapshot vị thế đang mở + chờ khớp + cooldown;
    ghi nguyên tử (tmp + replace) sau mỗi thay đổi, restart không mất lệnh.

Chạy nhanh:  python shadow.py   -> in thống kê + verdict hiện tại.
"""
import json
import math
import os
import threading
import time

# ---------------------------------------------------------------- hằng số
FEE_SIDE = 0.0002          # phí taker mỗi chiều (khớp backtest_mtf)
SLIP_SIDE = 0.0001         # trượt giá mỗi chiều (khớp backtest_mtf)
SCORE_FLOOR = 60.0         # sàn ghi sổ bóng
MAX_HOLD_MIN = 240         # giữ tối đa 240 phút = 48 nến M5
COOLDOWN_MIN = 15          # nghỉ 15 phút = 3 nến M5 sau khi đóng
VERDICT_MIN_N = 50         # số lệnh đóng tối thiểu mỗi lớp để chốt ngưỡng
ADAPT_MIN_N = 20           # số lệnh tối thiểu mỗi họ để tính trọng số thích ứng
ADAPT_K = 0.5              # hệ số chuyển chênh lệch avgR -> trọng số
W_MIN, W_MAX = 0.7, 1.3    # trần/sàn trọng số họ thích ứng
RISK_PCT = 1.0             # quy đổi MaxDD: rủi ro 1%/lệnh (như journal/backtest)

BAND_LOW = "60-64.9"
BAND_MID = "65-69.9"
BAND_HIGH = "70+"

# Phân loại họ chiến lược cho "sleeve" (tay áo) của lệnh:
#   trend   — họ đi theo xu hướng/phá vỡ
#   counter — họ ngược xu hướng (hồi quy, phân kỳ, fade tin)
#   còn lại (composite/pattern/session/stat) là họ trung tính, không tính phiếu.
TREND_FAMS = {"trend", "pullback", "breakout", "momentum", "structure"}
COUNTER_FAMS = {"meanrev", "divergence", "news"}
ALL_FAMS = ["trend", "pullback", "breakout", "momentum", "structure",
            "meanrev", "divergence", "news",
            "composite", "pattern", "session", "stat"]

_HERE = os.path.dirname(os.path.abspath(__file__))


def band_of(score):
    """Vùng điểm của một tín hiệu."""
    s = float(score)
    if s < 65.0:
        return BAND_LOW
    if s < 70.0:
        return BAND_MID
    return BAND_HIGH


def sleeve_of(families):
    """trend / counter / mixed theo thành phần họ của tín hiệu.

    Chỉ các họ trend/counter mới có phiếu; tỷ lệ phiếu trend ≥ 2/3 -> trend,
    ≤ 1/3 -> counter, còn lại (kể cả không họ nào có phiếu) -> mixed.
    """
    fams = list(families or [])
    nt = sum(1 for f in fams if f in TREND_FAMS)
    nc = sum(1 for f in fams if f in COUNTER_FAMS)
    if nt + nc == 0:
        return "mixed"
    share = nt / (nt + nc)
    if share >= 2 / 3:
        return "trend"
    if share <= 1 / 3:
        return "counter"
    return "mixed"


def _levels(direction, entry, atr_v, sl_mult, tp_mult, min_rr):
    """SL/TP theo ATR — cùng công thức strategy._levels (không làm tròn giá)."""
    if not atr_v or atr_v <= 0 or entry <= 0:
        return None, None
    if direction == "long":
        sl = entry - sl_mult * atr_v
        tp = entry + tp_mult * atr_v
    else:
        sl = entry + sl_mult * atr_v
        tp = entry - tp_mult * atr_v
    risk = abs(entry - sl)
    if risk <= 0:
        return None, None
    if (direction == "long" and not (sl < entry < tp)) or \
       (direction == "short" and not (tp < entry < sl)):
        return None, None
    if abs(tp - entry) / risk < min_rr:
        tp = entry + min_rr * risk if direction == "long" else entry - min_rr * risk
        if abs(tp - entry) / risk < min_rr:
            return None, None
    return sl, tp


def _pf(rs):
    """Profit factor theo R: tổng R dương / |tổng R âm|. Không có lệnh thua -> inf."""
    pos = sum(r for r in rs if r > 0)
    neg = sum(r for r in rs if r <= 0)
    if neg == 0:
        return float("inf") if pos > 0 else 0.0
    return pos / abs(neg)


def _max_dd_pct(rs):
    """MaxDD % trên đường vốn tích lũy rủi ro 1%/lệnh (như journal.stats)."""
    eq = peak = 100.0
    dd = 0.0
    for r in rs:
        eq *= (1 + r * RISK_PCT / 100)
        peak = max(peak, eq)
        if peak > 0:
            dd = max(dd, (peak - eq) / peak * 100)
    return dd


def _group_stats(rs):
    """Thống kê một nhóm lệnh theo danh sách R (theo thứ tự thời gian)."""
    if not rs:
        return {"n": 0, "win_pct": 0.0, "pf": 0.0, "net_r": 0.0,
                "avg_r": 0.0, "max_dd_pct": 0.0}
    pf = _pf(rs)
    return {
        "n": len(rs),
        "win_pct": round(100 * sum(1 for r in rs if r > 0) / len(rs), 1),
        "pf": (round(pf, 2) if pf != float("inf") else "∞"),
        "net_r": round(sum(rs), 2),
        "avg_r": round(sum(rs) / len(rs), 3),
        "max_dd_pct": round(_max_dd_pct(rs), 1),
    }


def _is_gated(row):
    """Lệnh bóng thuộc tập 'đủ cổng vào lệnh thật' (trừ ngưỡng điểm)."""
    return bool(row.get("gate_pass")) and bool(row.get("min_sl_ok"))


class ShadowBook:
    """Sổ bóng: nhận tín hiệu đã chấm điểm + nến M1, tự khớp/đóng lệnh ảo.

    Cách dùng (coordinator móc vào scanner):
        book = ShadowBook(cfg=cfg)
        # mỗi vòng quét, với mỗi cặp: nạp nến M1 đã đóng TRƯỚC, rồi mới observe
        book.on_candle(sym, ts, o, h, l, c)
        book.observe(sym, direction, sd, signal_ts=ts_cua_nen_tin_hieu,
                     atr_m5=info["atr_m5"], bias=info["bias"],
                     m60_dir=info["m60_dir"], regime=regime_m5_name)
    """

    def __init__(self, base_dir=None, cfg=None, *,
                 score_floor=SCORE_FLOOR, max_hold_min=MAX_HOLD_MIN,
                 cooldown_min=COOLDOWN_MIN, fee_side=FEE_SIDE, slip_side=SLIP_SIDE,
                 slot_mode="direction"):
        # slot_mode="direction" (mặc định): 1 vị thế ảo / (cặp, hướng) —
        #   đúng luật chống trùng gốc. Hệ quả đo được ở replay 7 ngày BTC:
        #   tín hiệu 60–64.9 rất dày, chiếm slot gần như liên tục, lớp
        #   65–69.9 bị đói mẫu (chỉ 2 lệnh đủ cổng/7 ngày).
        # slot_mode="band": 1 vị thế ảo / (cặp, hướng, vùng điểm) — mỗi lớp
        #   điểm tích lũy độc lập, so ngưỡng sạch hơn. Đổi mode là quyết định
        #   vận hành riêng, không tự bật.
        if slot_mode not in ("direction", "band"):
            raise ValueError(f"slot_mode không hợp lệ: {slot_mode}")
        self.slot_mode = slot_mode
        self.base_dir = base_dir or _HERE
        self.jsonl_path = os.path.join(self.base_dir, "shadow.jsonl")
        self.open_path = os.path.join(self.base_dir, "shadow_open.json")
        self.score_floor = float(score_floor)
        self.max_hold_min = int(max_hold_min)
        self.cooldown_min = int(cooldown_min)
        self.cost_side = float(fee_side) + float(slip_side)
        # cấu hình SL/TP lấy từ cfg nếu có (khớp lệnh thật), không thì mặc định v4
        self.sl_scale = float(getattr(cfg, "sl_scale", 2.0))
        self.tp_scale = float(getattr(cfg, "tp_scale", 2.0))
        self.min_rr = float(getattr(cfg, "min_rr", 1.3))
        self.min_sl_bps = float(getattr(cfg, "min_sl_bps", 15.0))
        self.score_threshold = float(getattr(cfg, "score_threshold", 70.0))
        self._lock = threading.Lock()
        self._open = {}        # (symbol, dir) -> vị thế ảo đang mở
        self._pending = {}     # (symbol, dir) -> tín hiệu chờ khớp open nến sau
        self._cooldown = {}    # (symbol, dir) -> mốc ts được mở lại
        self._last_ts = {}     # symbol -> ts nến M1 cuối đã nạp
        self._load_snapshot()

    def _key(self, symbol, direction, band=None):
        if self.slot_mode == "band":
            return (symbol, direction, band)
        return (symbol, direction)

    # ------------------------------------------------------------ lưu trữ
    def _load_snapshot(self):
        try:
            with open(self.open_path, "r", encoding="utf-8") as f:
                snap = json.load(f)
        except Exception:
            return
        for pos in snap.get("open", []):
            self._open[self._key(pos["symbol"], pos["dir"], pos.get("band"))] = pos
        for pen in snap.get("pending", []):
            self._pending[self._key(pen["symbol"], pen["dir"], pen.get("band"))] = pen
        for key, until in snap.get("cooldown", {}).items():
            parts = key.split("|")
            if len(parts) == 3:
                self._cooldown[(parts[0], parts[1], parts[2])] = int(until)
            elif len(parts) == 2:
                self._cooldown[(parts[0], parts[1])] = int(until)
        self._last_ts = {k: int(v) for k, v in snap.get("last_ts", {}).items()}

    def _save_snapshot(self):
        snap = {
            "open": list(self._open.values()),
            "pending": list(self._pending.values()),
            "cooldown": {"|".join(map(str, k)): u for k, u in self._cooldown.items()},
            "last_ts": self._last_ts,
        }
        tmp = self.open_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False)
            os.replace(tmp, self.open_path)
        except Exception:
            pass

    def _append_closed(self, row):
        try:
            with open(self.jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def load_closed(self):
        rows = []
        try:
            with open(self.jsonl_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            rows.append(json.loads(line))
                        except Exception:
                            continue
        except FileNotFoundError:
            pass
        # khử trùng theo id: nếu tiến trình chết giữa lúc append jsonl và lúc
        # ghi snapshot, nến có thể bị nạp lại sau restart và đóng trùng một
        # lệnh — giữ dòng đầu tiên cho mỗi id.
        seen, uniq = set(), []
        for r in rows:
            rid = r.get("id")
            if rid in seen:
                continue
            seen.add(rid)
            uniq.append(r)
        uniq.sort(key=lambda r: r.get("ts_close", 0))
        return uniq

    # ------------------------------------------------------------ nhận tín hiệu
    def observe(self, symbol, direction, sd, *, signal_ts, atr_m5,
                bias=None, m60_dir=None, regime=""):
        """Ghi nhận một tín hiệu đã chấm điểm (sd = mtf.score_direction[direction]).

        signal_ts: mốc mở (epoch giây) của nến M1 tín hiệu — lệnh ảo sẽ khớp
        ở open của nến M1 đầu tiên có ts > signal_ts.
        Trả về chuỗi trạng thái: "pending" | "updated" | "ignored:<lý do>".
        """
        score = float(sd.get("score", 0.0))
        if score < self.score_floor:
            return "ignored:score"
        if not atr_m5 or float(atr_m5) <= 0:
            return "ignored:atr"
        signal_ts = int(signal_ts)
        key = self._key(symbol, direction, band_of(score))
        with self._lock:
            if key in self._open:
                return "ignored:open"
            until = self._cooldown.get(key)
            if until is not None and signal_ts < until:
                return "ignored:cooldown"
            pen = self._pending.get(key)
            if pen is not None:
                if pen["ts_signal"] == signal_ts:
                    self._fill_pending_fields(pen, sd, atr_m5, bias, m60_dir, regime)
                    self._save_snapshot()
                    return "updated"
                return "ignored:pending"
            pen = {"id": f"{symbol}-{direction}-{signal_ts}",
                   "symbol": symbol, "dir": direction, "ts_signal": signal_ts}
            self._fill_pending_fields(pen, sd, atr_m5, bias, m60_dir, regime)
            self._pending[key] = pen
            self._save_snapshot()
            return "pending"

    def _fill_pending_fields(self, pen, sd, atr_m5, bias, m60_dir, regime):
        score = float(sd.get("score", 0.0))
        families = list(sd.get("families", []))
        bias_oppose = float(sd.get("bias_oppose", 0.0))
        m60_ok = (m60_dir is None or m60_dir == pen["dir"])
        pen.update({
            "score": round(score, 1),
            "band": band_of(score),
            "strat": sd.get("strat"),
            "breadth": sd.get("breadth"),
            "bias": (round(float(bias), 1) if bias is not None else None),
            "bias_c": sd.get("bias_c"),
            "bias_oppose": round(bias_oppose, 1),
            "regime_c": sd.get("regime_c"),
            "regime": regime or "",
            "m60_dir": m60_dir,
            "m60_ok": m60_ok,
            "gate_pass": bool(m60_ok and bias_oppose < 30),
            "families": families,
            "names": list(sd.get("names", [])),
            "sleeve": sleeve_of(families),
            "atr_m5": float(atr_m5),
            "sl_mult": float(sd.get("sl_mult", 0.0)) * self.sl_scale,
            "tp_mult": float(sd.get("tp_mult", 0.0)) * self.tp_scale,
        })

    # ------------------------------------------------------------ nạp nến M1
    def on_candle(self, symbol, ts, o, h, l, c):
        """Nạp một nến M1 đã đóng: khớp lệnh chờ + cập nhật lệnh đang mở.

        Trả về danh sách lệnh bóng vừa đóng trong nến này (thường rỗng).
        Nến trùng/lùi thời gian bị bỏ qua để an toàn khi scanner nạp lại.
        """
        ts = int(ts)
        closed = []
        with self._lock:
            if ts <= self._last_ts.get(symbol, -1):
                return []
            self._last_ts[symbol] = ts
            # 1) khớp các tín hiệu chờ của cặp này ở open nến hiện tại
            for key in [k for k in self._pending if k[0] == symbol]:
                pen = self._pending[key]
                if ts <= pen["ts_signal"]:
                    continue
                del self._pending[key]
                entry = float(o)
                sl, tp = _levels(pen["dir"], entry, pen["atr_m5"],
                                 pen["sl_mult"], pen["tp_mult"], self.min_rr)
                if sl is None:
                    continue
                dist = abs(entry - sl)
                dist_bps = dist / entry * 10000
                pen.update({
                    "entry": entry, "sl": sl, "tp": tp, "dist": dist,
                    "dist_bps": round(dist_bps, 1),
                    "min_sl_ok": bool(dist_bps >= self.min_sl_bps),
                    "ts_open": ts,
                })
                pen["would_be_live"] = bool(
                    pen["score"] >= self.score_threshold
                    and pen["gate_pass"] and pen["min_sl_ok"])
                # v5.1: biến thể thoát lệnh song song "chốt 50% tại +1.5R + BE"
                pen["p_sl"] = sl
                pen["partial_r"] = None
                pen["p_exit"] = None
                pen["p_reason"] = None
                self._open[key] = pen
            # 2) cập nhật lệnh đang mở (kể cả lệnh vừa khớp — như backtest)
            for key in [k for k in self._open if k[0] == symbol]:
                pos = self._open[key]
                self._update_partial_variant(pos, ts, o, h, l, c)
                exit_price, reason = None, None
                if pos["dir"] == "long":
                    if l <= pos["sl"]:
                        exit_price, reason = pos["sl"], "SL"
                    elif h >= pos["tp"]:
                        exit_price, reason = pos["tp"], "TP"
                else:
                    if h >= pos["sl"]:
                        exit_price, reason = pos["sl"], "SL"
                    elif l <= pos["tp"]:
                        exit_price, reason = pos["tp"], "TP"
                if exit_price is None and ts - pos["ts_open"] >= self.max_hold_min * 60:
                    exit_price, reason = float(c), "TIME"
                if exit_price is None:
                    continue
                del self._open[key]
                row = self._close_row(pos, exit_price, reason, ts)
                self._append_closed(row)
                closed.append(row)
                self._cooldown[key] = ts + self.cooldown_min * 60
            self._save_snapshot()
        return closed

    def _update_partial_variant(self, pos, ts, o, h, l, c):
        """Biến thể partial15 chạy song song trên cùng lệnh bóng (v5.1 A/B thoát lệnh).

        Chốt 50% khi giá thuận lợi chạm +1.5R, phần còn lại dời SL về hòa vốn.
        Thoát của phần còn lại xét độc lập (SL trước TP như bản cố định).
        """
        if pos.get("p_exit") is not None:
            return
        d, entry, dist = pos["dir"], pos["entry"], pos["dist"]
        p_sl = pos.get("p_sl", pos["sl"])
        # thoát phần còn lại với p_sl hiện tại
        xp, rs = None, None
        if d == "long":
            if l <= p_sl:
                xp, rs = p_sl, ("BE" if p_sl == entry and pos["sl"] != entry else "SL")
            elif h >= pos["tp"]:
                xp, rs = pos["tp"], "TP"
        else:
            if h >= p_sl:
                xp, rs = p_sl, ("BE" if p_sl == entry and pos["sl"] != entry else "SL")
            elif l <= pos["tp"]:
                xp, rs = pos["tp"], "TP"
        if xp is None and ts - pos["ts_open"] >= self.max_hold_min * 60:
            xp, rs = float(c), "TIME"
        if xp is not None:
            pos["p_exit"], pos["p_reason"] = float(xp), rs
            return
        # kích hoạt chốt 50% tại +1.5R (xét sau thoát, áp dụng từ nến sau)
        if pos.get("partial_r") is None:
            trig = entry + 1.5 * dist if d == "long" else entry - 1.5 * dist
            hit = (h >= trig) if d == "long" else (l <= trig)
            if hit:
                cost = (entry * self.cost_side + trig * self.cost_side) / dist
                pos["partial_r"] = round(1.5 - cost, 4)
                pos["p_sl"] = entry

    def _partial_r(self, pos, fixed_exit_price):
        """R của biến thể partial15 cho một lệnh bóng vừa đóng (None nếu chưa kích hoạt)."""
        if pos.get("partial_r") is None:
            return None
        d, entry, dist = pos["dir"], pos["entry"], pos["dist"]
        xp = pos.get("p_exit")
        if xp is None:
            xp = fixed_exit_price
        gross = ((xp - entry) / dist) if d == "long" else ((entry - xp) / dist)
        cost = (entry * self.cost_side + xp * self.cost_side) / dist
        return round(0.5 * pos["partial_r"] + 0.5 * (gross - cost), 4)

    def _close_row(self, pos, exit_price, reason, ts_close):
        entry, dist = pos["entry"], pos["dist"]
        gross = ((exit_price - entry) / dist if pos["dir"] == "long"
                 else (entry - exit_price) / dist)
        cost_r = (entry * self.cost_side + exit_price * self.cost_side) / dist
        row = dict(pos)
        row.update({
            "exit": exit_price,
            "reason": reason,
            "ts_close": ts_close,
            "ts_close_str": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(ts_close)),
            "bars_held": (ts_close - pos["ts_open"]) // 60 + 1,
            "hold_min": (ts_close - pos["ts_open"]) // 60,
            "gross_r": round(gross, 4),
            "cost_r": round(cost_r, 4),
            "r": round(gross - cost_r, 4),
            "r_partial": self._partial_r(pos, exit_price),
        })
        return row

    # ------------------------------------------------------------ truy vấn
    def open_positions(self):
        """Vị thế ảo đang mở + tín hiệu chờ khớp (cho dashboard)."""
        with self._lock:
            return {"open": [dict(p) for p in self._open.values()],
                    "pending": [dict(p) for p in self._pending.values()]}

    def stats(self, rows=None):
        """Thống kê lệnh bóng đã đóng: tổng, theo vùng điểm, họ, sleeve, cặp.

        by_band_gated chỉ tính tập đủ cổng (gate_pass + min_sl_ok) — tập so
        sánh chính cho quyết định ngưỡng. by_family: một lệnh thuộc nhiều họ
        thì tính vào từng họ (tổng n các họ > tổng lệnh — có chủ đích).
        """
        if rows is None:
            rows = self.load_closed()
        rows = sorted(rows, key=lambda r: r.get("ts_close", 0))

        def grp(sub):
            return _group_stats([float(r["r"]) for r in sub])

        by_band, by_band_gated = {}, {}
        for band in (BAND_LOW, BAND_MID, BAND_HIGH):
            by_band[band] = grp([r for r in rows if r.get("band") == band])
            by_band_gated[band] = grp([r for r in rows
                                       if r.get("band") == band and _is_gated(r)])
        by_family = {}
        fams_seen = set(ALL_FAMS)
        for r in rows:
            fams_seen.update(r.get("families", []))
        for fam in sorted(fams_seen):
            sub = [r for r in rows if fam in r.get("families", [])]
            if sub:
                by_family[fam] = grp(sub)
        by_sleeve = {s: grp([r for r in rows if r.get("sleeve") == s])
                     for s in ("trend", "counter", "mixed")}
        by_symbol = {}
        for r in rows:
            by_symbol.setdefault(r.get("symbol", "?"), []).append(r)
        by_symbol = {k: grp(v) for k, v in sorted(by_symbol.items())}
        # v5.1: A/B thoát lệnh trên cùng lệnh bóng (chỉ lệnh có r_partial mới so được)
        paired = [r for r in rows if r.get("r_partial") is not None]
        gated_paired = [r for r in paired if _is_gated(r)]
        def exit_cmp(sub):
            fx = _group_stats([float(r["r"]) for r in sub])
            pa = _group_stats([float(r["r_partial"]) for r in sub])
            return {"fixed": fx, "partial15": pa,
                    "delta_exp": round(pa["avg_r"] - fx["avg_r"], 3),
                    "n_triggered": len(sub)}
        return {
            "exit_compare": exit_cmp(paired),
            "exit_compare_gated": exit_cmp(gated_paired),
            "overall": grp(rows),
            "by_band": by_band,
            "by_band_gated": by_band_gated,
            "by_family": by_family,
            "by_sleeve": by_sleeve,
            "by_symbol": by_symbol,
            "open_n": len(self._open),
            "pending_n": len(self._pending),
        }

    def verdict(self, rows=None, min_n=VERDICT_MIN_N):
        """So lớp 65–69.9 với lớp ≥70 trên tập đủ cổng để chốt ngưỡng.

        Tiêu chí chốt trước (tờ quyết định v4): lớp đạt PF ≥ 1,15 và
        MaxDD ≤ 15% mới được xét tiền thật nhỏ; PF < 1,0 sau ≥50 lệnh thì
        dừng lớp đó. Chưa đủ lệnh thì trả về số còn thiếu từng lớp.
        """
        if rows is None:
            rows = self.load_closed()
        gated = [r for r in rows if _is_gated(r)]
        mid = [float(r["r"]) for r in gated if r.get("band") == BAND_MID]
        high = [float(r["r"]) for r in gated if r.get("band") == BAND_HIGH]
        low = [float(r["r"]) for r in gated if r.get("band") == BAND_LOW]
        out = {
            "min_n": min_n,
            "mid_65_69": _group_stats(mid),
            "high_70": _group_stats(high),
            "low_60_64": _group_stats(low),
            "ready": len(mid) >= min_n and len(high) >= min_n,
            "missing": {"65-69.9": max(0, min_n - len(mid)),
                        "70+": max(0, min_n - len(high))},
        }
        if not out["ready"]:
            out["suggestion"] = (
                f"Chưa đủ dữ liệu chốt ngưỡng: lớp 65–69.9 còn thiếu "
                f"{out['missing']['65-69.9']} lệnh, lớp ≥70 còn thiếu "
                f"{out['missing']['70+']} lệnh (cần ≥{min_n} lệnh đóng đủ cổng mỗi lớp). "
                f"Giữ nguyên ngưỡng 70 cho lệnh thật, sổ bóng ghi tiếp.")
            return out
        pf_mid, pf_high = _pf(mid), _pf(high)
        avg_mid = sum(mid) / len(mid)
        avg_high = sum(high) / len(high)
        dd_mid = _max_dd_pct(mid)
        # sai số chuẩn của chênh lệch avgR (tham khảo, không phải kiểm định chặt)
        def _se(rs):
            m = sum(rs) / len(rs)
            var = sum((x - m) ** 2 for x in rs) / max(1, len(rs) - 1)
            return math.sqrt(var / len(rs))
        se = math.sqrt(_se(mid) ** 2 + _se(high) ** 2)
        z = (avg_mid - avg_high) / se if se > 0 else 0.0
        out["avg_r_diff"] = round(avg_mid - avg_high, 3)
        out["avg_r_diff_se"] = round(se, 3)
        out["avg_r_diff_z"] = round(z, 2)
        mid_ok = pf_mid >= 1.15 and dd_mid <= 15 and avg_mid > 0
        if mid_ok and pf_mid >= pf_high:
            sugg = ("HẠ NGƯỠNG XUỐNG 65: lớp 65–69.9 đạt PF ≥1,15, MaxDD ≤15% "
                    "và không kém lớp ≥70 trên dữ liệu paper thật.")
        elif pf_mid < 1.0:
            sugg = ("GIỮ NGƯỠNG 70: lớp 65–69.9 có PF <1,0 sau ≥50 lệnh — "
                    "dừng xét lớp này theo tiêu chí chốt trước.")
        elif pf_high < 1.0 and pf_mid >= 1.0:
            sugg = ("Lớp ≥70 yếu hơn lớp 65–69.9 (PF ≥70 <1,0) nhưng lớp "
                    "65–69.9 chưa đạt PF 1,15 — paper tiếp tới 100 lệnh/lớp "
                    "trước khi hạ ngưỡng.")
        else:
            sugg = ("Chưa phân thắng bại rõ (cả hai lớp quanh PF 1,0–1,15) — "
                    "paper tiếp tới 100 lệnh/lớp, giữ ngưỡng 70 cho lệnh thật.")
        out["suggestion"] = sugg
        return out

    def adaptive_weights(self, rows=None, min_n=ADAPT_MIN_N, k=ADAPT_K):
        """Trọng số họ thích ứng từ kết quả sổ bóng (CHỈ để hiển thị/so sánh).

        w_họ = kẹp[0,7..1,3]( 1 + (avgR_họ − avgR_chung) × k × n/(n+20) )
        Hệ số n/(n+20) là shrinkage: họ ít lệnh bị kéo về 1,0. Họ chưa đủ
        min_n lệnh đóng (tập đủ cổng) giữ w = 1,0. Hàm này KHÔNG tự đổi
        điểm vào lệnh thật — muốn áp dụng phải qua quyết định riêng.
        """
        if rows is None:
            rows = self.load_closed()
        gated = [r for r in rows if _is_gated(r)]
        if not gated:
            return {"n_trades": 0, "overall_avg_r": 0.0,
                    "weights": {f: {"w": 1.0, "n": 0, "avg_r": None} for f in ALL_FAMS}}
        overall_avg = sum(float(r["r"]) for r in gated) / len(gated)
        weights = {}
        fams_seen = set(ALL_FAMS)
        for r in gated:
            fams_seen.update(r.get("families", []))
        for fam in sorted(fams_seen):
            rs = [float(r["r"]) for r in gated if fam in r.get("families", [])]
            n = len(rs)
            if n >= min_n:
                avg_f = sum(rs) / n
                shrink = n / (n + 20)
                w = 1 + (avg_f - overall_avg) * k * shrink
                w = max(W_MIN, min(W_MAX, w))
                weights[fam] = {"w": round(w, 3), "n": n, "avg_r": round(avg_f, 3)}
            else:
                weights[fam] = {"w": 1.0, "n": n,
                                "avg_r": (round(sum(rs) / n, 3) if n else None)}
        return {"n_trades": len(gated), "overall_avg_r": round(overall_avg, 3),
                "weights": weights}


def _fmt_group(name, g):
    return (f"{name:<12} n={g['n']:>4}  win {g['win_pct']:>5}%  PF {g['pf']}  "
            f"netR {g['net_r']:>+8}  avgR {g['avg_r']:>+6}  MaxDD {g['max_dd_pct']}%")


def main():
    book = ShadowBook()
    st = book.stats()
    print("SỔ BÓNG MEXC TURBO — lệnh ảo điểm ≥60 (không phải lệnh thật)")
    print(_fmt_group("TỔNG", st["overall"]))
    print("-- theo vùng điểm (tập đủ cổng M60/bias/min-SL) --")
    for band in (BAND_LOW, BAND_MID, BAND_HIGH):
        print(_fmt_group(band, st["by_band_gated"][band]))
    print("-- theo sleeve --")
    for s in ("trend", "counter", "mixed"):
        print(_fmt_group(s, st["by_sleeve"][s]))
    print(f"Đang mở: {st['open_n']} lệnh ảo, chờ khớp: {st['pending_n']}")
    v = book.verdict()
    print("\nVERDICT:", v["suggestion"])
    aw = book.adaptive_weights()
    print(f"\nTrọng số họ thích ứng (tham khảo, từ {aw['n_trades']} lệnh đủ cổng):")
    for fam, w in sorted(aw["weights"].items(), key=lambda kv: -kv[1]["w"]):
        print(f"  {fam:<12} w={w['w']}  n={w['n']}  avgR={w['avg_r']}")


if __name__ == "__main__":
    main()
