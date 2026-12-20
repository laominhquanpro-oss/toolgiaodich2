# -*- coding: utf-8 -*-
"""Quản trị rủi ro: sizing theo % rủi ro, trần lỗ ngày, chặn lệnh đồng thời, cooldown."""
import datetime
import threading
import time
from decimal import Decimal, ROUND_DOWN


class RiskManager:
    def __init__(self, cfg, client):
        self.cfg = cfg
        self.client = client
        self.lock = threading.Lock()

        self.risk_pct = cfg.risk_pct                 # chỉnh runtime qua /risk
        self.halted = False
        self.halt_reason = ""
        self.day_start_equity = None
        self.day_key = self._today()

        self.paper_balance = cfg.paper_balance
        self.trade_cd = {}     # symbol -> ts lần vào lệnh cuối
        self.signal_cd = {}    # symbol -> ts gửi tín hiệu cuối

    @staticmethod
    def _today():
        return datetime.date.today().isoformat()

    # ---------- cooldown ----------
    def in_cooldown(self, symbol):
        last = self.trade_cd.get(symbol)
        return bool(last and time.time() - last < self.cfg.cooldown_min * 60)

    def mark_traded(self, symbol):
        self.trade_cd[symbol] = time.time()

    def signal_recent(self, symbol, window_min=None):
        w = (window_min if window_min is not None else self.cfg.cooldown_min) * 60
        last = self.signal_cd.get(symbol)
        return bool(last and time.time() - last < w)

    def mark_signal(self, symbol):
        self.signal_cd[symbol] = time.time()

    # ---------- chặn theo ngày ----------
    def begin_day(self, equity):
        with self.lock:
            if self.day_key != self._today():
                self.day_key = self._today()
                self.day_start_equity = equity
                self.halted = False
                self.halt_reason = ""
            elif self.day_start_equity is None:
                self.day_start_equity = equity

    def check_daily(self, equity):
        """Trả về True nếu VỪA bị chặn (để gửi thông báo)."""
        self.begin_day(equity)
        with self.lock:
            if self.halted or not self.day_start_equity:
                return False
            floor = self.day_start_equity * (1 - self.cfg.daily_max_loss_pct / 100.0)
            if equity <= floor:
                self.halted = True
                self.halt_reason = (
                    f"lỗ {self.cfg.daily_max_loss_pct}% trong ngày "
                    f"({equity:.2f} ≤ {floor:.2f} USDT)"
                )
                return True
        return False

    def clear_halt(self, reason="người dùng bỏ chặn thủ công"):
        with self.lock:
            self.halted = False
            self.halt_reason = ""
            # bắt đầu lại từ equity hiện tại để không chặn ngay lập tức
        if self.day_start_equity is None and reason:
            pass

    # ---------- kiểm tra trước khi vào lệnh ----------
    def can_open(self, symbol, n_open_positions):
        if self.halted:
            return False, f"ĐÃ DỪNG HÔM NAY — {self.halt_reason}"
        if self.in_cooldown(symbol):
            remain = self.cfg.cooldown_min * 60 - (time.time() - self.trade_cd[symbol])
            return False, f"cooldown {symbol}, còn {int(remain // 60)} phút"
        if n_open_positions >= self.cfg.max_concurrent:
            return False, f"đã đủ {self.cfg.max_concurrent} lệnh đồng thời"
        return True, ""

    # ---------- tính khối lượng (số hợp đồng) ----------
    def size_vol(self, balance, entry, sl, symbol, leverage=None):
        """
        vol = rủi ro tiền / (khoảng cách SL × contractSize),
        giới hạn bởi trần margin. Trả về (vol, margin, risk_amount) hoặc (0,0,risk).
        """
        lev = leverage or self.cfg.leverage
        risk_amt = balance * self.risk_pct / 100.0 * 0.95   # dư 5% cho phí taker
        dist = abs(entry - sl)
        if dist <= 0:
            return 0, 0.0, risk_amt
        try:
            cs = self.client.contract_size(symbol)
            vol_scale = int(self.client.contract(symbol).get("volScale") or 0)
            min_vol = self.client.min_vol(symbol)
            max_vol = float(self.client.contract(symbol).get("maxVol") or 10 ** 12)
        except Exception:
            return 0, 0.0, risk_amt

        vol_risk = risk_amt / (dist * cs)
        margin_budget = balance * self.cfg.max_margin_pct / 100.0
        vol_margin = (margin_budget * lev) / (cs * entry) if entry > 0 else 0

        vol = min(vol_risk, vol_margin, max_vol)
        q = Decimal(str(vol)).quantize(Decimal(1).scaleb(-vol_scale), rounding=ROUND_DOWN)
        vol = float(q)
        if vol < min_vol:
            return 0, 0.0, risk_amt
        margin = vol * cs * entry / lev
        return vol, margin, risk_amt
