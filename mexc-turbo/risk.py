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
        self._peak_equity = None   # đỉnh vốn phiên (cho giảm rủi ro theo drawdown)

    def dd_factor(self, balance):
        """Giảm rủi ro khi đang drawdown sâu: DD>8% → ×0.5, DD>12% → ×0.25."""
        if not balance or balance <= 0:
            return 1.0
        self._peak_equity = max(self._peak_equity or balance, balance)
        dd = (self._peak_equity - balance) / self._peak_equity * 100
        if dd > 12:
            return 0.25
        if dd > 8:
            return 0.5
        return 1.0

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

    # ---------- trần rủi ro danh mục (tương quan) ----------
    def portfolio_risk_pct(self, open_positions):
        """
        Tổng rủi ro % vốn của các vị thế đang mở, tính theo hướng.
        BTC/ETH/SOL tương quan cao: 3 lệnh LONG 1% cùng lúc ≈ 1 lệnh 3% khi thị trường sập.
        open_positions: list dict có 'direction' và 'risk_pct' (hoặc 'risk_amount'+'balance').
        """
        same = {"long": 0.0, "short": 0.0}
        for p in open_positions or []:
            d = p.get("direction")
            if d in same:
                same[d] += float(p.get("risk_pct") or self.risk_pct)
        return same

    def can_open_portfolio(self, direction, open_positions):
        cap = getattr(self.cfg, "max_portfolio_risk_pct", 2.5)
        same = self.portfolio_risk_pct(open_positions)
        if same.get(direction, 0.0) + self.risk_pct > cap:
            return False, (f"trần rủi ro danh mục: hướng {direction.upper()} đang "
                           f"{same[direction]:.1f}% + {self.risk_pct:.1f}% > {cap}% "
                           f"(các cặp tương quan cao)")
        return True, ""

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
    def size_vol(self, balance, entry, sl, symbol, leverage=None, vol_factor=1.0):
        """
        vol = rủi ro tiền / (khoảng cách SL × contractSize),
        giới hạn bởi trần margin + trần notional. risk nhân vol_factor (0.5–1.25)
        và hệ số drawdown. Trả về (vol, margin, risk_amount) hoặc (0,0,risk).
        """
        lev = leverage or self.cfg.leverage
        vf = min(1.25, max(0.5, float(vol_factor or 1.0))) if getattr(self.cfg, "vol_factor_enabled", True) else 1.0
        risk_amt = balance * self.risk_pct / 100.0 * 0.95 * vf * self.dd_factor(balance)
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
        # trần notional: ATR quá thấp không được thổi size lên nhiều lần vốn
        vol_notional = (balance * getattr(self.cfg, "max_notional_x", 4.0)) / (cs * entry) if entry > 0 else 0

        vol = min(vol_risk, vol_margin, vol_notional, max_vol)
        q = Decimal(str(vol)).quantize(Decimal(1).scaleb(-vol_scale), rounding=ROUND_DOWN)
        vol = float(q)
        if vol < min_vol:
            return 0, 0.0, risk_amt
        margin = vol * cs * entry / lev
        return vol, margin, risk_amt
