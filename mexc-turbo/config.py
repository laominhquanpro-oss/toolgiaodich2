# -*- coding: utf-8 -*-
"""Đấy cấu hình: đọc file .env + biến môi trường, kiểm tra hợp lệ."""
import os

_ALLOWED_TF = {"Min1", "Min5", "Min15", "Min30", "Min60", "Hour4", "Hour8", "Day1"}


def _load_dotenv(path=".env"):
    try:
        from dotenv import load_dotenv
        load_dotenv(path)
        return
    except ImportError:
        pass
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def _s(k, d=""):
    return os.environ.get(k, d).strip()


def _b(k, d):
    return _s(k, str(d)).lower() in ("1", "true", "yes", "on")


def _i(k, d):
    try:
        return int(_s(k, str(d)))
    except ValueError:
        return d


def _f(k, d):
    try:
        return float(_s(k, str(d)))
    except ValueError:
        return d


def _norm_symbol(sym):
    sym = sym.strip().upper().replace("/", "_").replace("-", "_")
    if "_" not in sym:
        sym += "_USDT"
    return sym


VERSION = "6.0"
LIVE_ACK_PHRASE = "TOI_HIEU_RUI_RO"


class Config:
    def __init__(self):
        # --- API / Telegram ---
        self.api_key = _s("MEXC_API_KEY")
        self.api_secret = _s("MEXC_API_SECRET")
        self.tg_token = _s("TG_BOT_TOKEN")
        self.tg_chat_id = _s("TG_CHAT_ID")

        # --- Chế độ ---
        mode = _s("TRADE_MODE", "paper").lower()
        if mode not in ("paper", "live"):
            mode = "paper"
        self.trade_mode = mode
        self.live_ack = _s("LIVE_ACK")
        self.dashboard_token = _s("DASHBOARD_TOKEN")
        self.auto_trade = _b("AUTO_TRADE", True)
        self.paper_balance = _f("PAPER_BALANCE", 1000.0)

        # --- Watchlist ---
        raw = _s("WATCHLIST", "BTC_USDT,ETH_USDT,SOL_USDT")
        wl = []
        for part in raw.split(","):
            p = part.strip()
            if p:
                wl.append(_norm_symbol(p))
        self.watchlist = wl or ["BTC_USDT"]

        self.timeframe = _s("TIMEFRAME", "Min60")
        if self.timeframe not in _ALLOWED_TF:
            self.timeframe = "Min60"
        self.scan_interval = max(5.0, _f("SCAN_INTERVAL", 20.0))
        self.focus_symbol = _norm_symbol(_s("SYMBOL", "BTC_USDT"))

        # --- Quản trị rủi ro ---
        # Mặc định 0.5%: backtest v5 cho DD 26.9% ở rủi ro 1% — quá sâu;
        # 0.5% đưa DD kỳ vọng về ~14%, khớp tiêu chí paper MaxDD ≤15%.
        self.risk_pct = min(10.0, max(0.1, _f("RISK_PCT", 0.5)))
        self.max_margin_pct = min(100.0, max(5.0, _f("MAX_MARGIN_PCT", 40.0)))
        self.max_concurrent = max(1, _i("MAX_CONCURRENT", 3))
        self.daily_max_loss_pct = max(0.5, _f("DAILY_MAX_LOSS_PCT", 5.0))
        self.cooldown_min = max(0.0, _f("COOLDOWN_MIN", 15.0))
        self.leverage = min(500, max(1, _i("LEVERAGE", 5)))
        self.margin_mode = "cross" if _s("MARGIN_MODE", "isolated").lower() == "cross" else "isolated"
        self.sl_atr = max(0.3, _f("SL_ATR", 1.5))
        self.tp_atr = max(0.3, _f("TP_ATR", 2.4))
        self.min_rr = max(0.1, _f("MIN_RR", 1.3))

        # --- 100 chiến lược + đồng thuận theo họ + regime (v3) ---
        try:
            import strategies_lib as _lib
            valid = set(_lib.REGISTRY) | set(_lib.ALIASES) | {"all"}
        except Exception:
            valid = {"all"}
        # Mặc định: bộ ELITE 12 chiến lược chọn từ backtest v3 (Min60, PF 1.25,
        # test PF 1.41). Đặt STRATEGIES=all để bật cả 100 chiến lược.
        _elite = ("vol_contraction_expansion,squeeze_15,ema_12_26,golden_cross,"
                  "ichimoku_cloud,adx_di_cross,macd_zero,squeeze_25,bos_swing,"
                  "news_fade,tema_cross,bb_breakout")
        # Chế độ đa khung (v4) dùng cả 100 chiến lược để chấm điểm; đơn khung dùng elite.
        _mtf_on = _s("MTF_MODE", "true").lower() in ("1", "true", "yes", "on")
        raw_s = _s("STRATEGIES", "all" if _mtf_on else _elite).lower()
        strat = [x.strip() for x in raw_s.split(",") if x.strip() in valid]
        self.strategies = strat or ["all"]
        self.min_agree = max(1, _i("MIN_AGREE", 2))
        self.confirm_window_min = max(1.0, _f("CONFIRM_WINDOW_MIN", 15.0))
        # 1 chiến lược điểm >= ngưỡng này + regime khớp -> vào lệnh không cần chờ đồng thuận
        self.single_strong = min(100.0, max(50.0, _f("SINGLE_STRONG", 82.0)))
        # --- Đa khung v4: M1/M3/M5 đánh chính, M15/M60/H4 bias, chấm điểm ≥70 ---
        self.mtf_mode = _s("MTF_MODE", "true").lower() in ("1", "true", "yes", "on")
        self.score_threshold = _f("SCORE_THRESHOLD", 70.0)
        self.min_sl_bps = _f("MIN_SL_BPS", 15.0)
        # SL/TP nhân hệ số này ở chế độ đa khung (backtest v4: ×2 thắng phí khung nhỏ)
        self.sl_scale = _f("SL_SCALE", 2.0)
        self.tp_scale = _f("TP_SCALE", 2.0)
        # Xác nhận khung lớn khi vào lệnh M1/M3/M5: m60 | bias | family | off
        self.htf_confirm = _s("HTF_CONFIRM", "m60").lower()
        # Trần tổng rủi ro cùng hướng (BTC/ETH/SOL tương quan cao)
        self.max_portfolio_risk_pct = _f("MAX_PORTFOLIO_RISK_PCT", 2.5)
        # --- v5: lớp học từ paper + bảo vệ vận hành ---
        self.shadow_enabled = _b("SHADOW_ENABLED", True)
        self.shadow_slot_mode = _s("SHADOW_SLOT_MODE", "band").lower()
        if self.shadow_slot_mode not in ("band", "direction"):
            self.shadow_slot_mode = "band"
        self.counter_shadow_enabled = _b("COUNTER_SHADOW_ENABLED", True)
        self.elite_shadow_enabled = _b("ELITE_SHADOW_ENABLED", True)
        self.candle_record = _b("CANDLE_RECORD", True)
        # Funding guard: warn (chỉ cảnh báo) | block (chặn vào lệnh ngược funding cực đoan
        # trong cửa sổ trước giờ funding) | off
        self.funding_guard = _s("FUNDING_GUARD", "block").lower()
        if self.funding_guard not in ("warn", "block", "off"):
            self.funding_guard = "block"
        self.funding_extreme = abs(_f("FUNDING_EXTREME", 0.0005))  # 0.05%/8h
        self.funding_window_min = max(0.0, _f("FUNDING_WINDOW_MIN", 30.0))
        # Watchdog: mất kết nối API quá ngần này phút khi có lệnh live -> cảnh báo dồn dập
        self.watchdog_alert_min = max(1.0, _f("WATCHDOG_ALERT_MIN", 5.0))
        # Trailing/BE: off (mặc định, chờ backtest v5) | be | atr | partial
        self.trail_mode = _s("TRAIL_MODE", "off").lower()
        if self.trail_mode not in ("off", "be", "atr", "partial"):
            self.trail_mode = "off"
        self.trail_be_r = max(0.3, _f("TRAIL_BE_R", 1.0))
        self.trail_atr_r = max(0.5, _f("TRAIL_ATR_R", 1.5))
        self.trail_atr_mult = max(0.5, _f("TRAIL_ATR_MULT", 1.5))
        # Lọc giờ chết UTC (vd "0,1,2,3"): trống = không lọc. Chỉ bật khi thống kê paper xấu.
        self.block_hours_utc = {int(x) for x in _s("BLOCK_HOURS_UTC", "").split(",")
                                if x.strip().isdigit() and 0 <= int(x.strip()) <= 23}
        # Vol targeting nhẹ (Carver): trần notional + hệ số vol + giảm rủi ro theo drawdown
        self.max_notional_x = max(1.0, _f("MAX_NOTIONAL_X", 4.0))        # × vốn / lệnh
        self.max_portfolio_notional_x = max(1.0, _f("MAX_PORTFOLIO_NOTIONAL_X", 8.0))
        self.vol_factor_enabled = _b("VOL_FACTOR_ENABLED", True)

        # --- Nâng cao ---
        self.market_order_type = _i("MARKET_ORDER_TYPE", 5)
        if self.market_order_type not in (5, 6):
            self.market_order_type = 5
        pm = _s("POSITION_MODE", "auto").lower()
        self.position_mode = pm if pm in ("auto", "oneway", "hedge") else "auto"

        self.hotkeys = {
            "long": _s("HK_LONG", "F1").upper(),
            "short": _s("HK_SHORT", "F2").upper(),
            "close": _s("HK_CLOSE", "F3").upper(),
            "closeall": _s("HK_CLOSEALL", "F4").upper(),
            "auto": _s("HK_AUTO", "F5").upper(),
            "status": _s("HK_STATUS", "F6").upper(),
            "score": _s("HK_SCORE", "F7").upper(),
            "pause": _s("HK_PAUSE", "F8").upper(),
        }

    @property
    def open_type(self):
        """1 = isolated, 2 = cross (theo MEXC)."""
        return 1 if self.margin_mode == "isolated" else 2

    @property
    def has_api(self):
        return bool(self.api_key and self.api_secret)

    def validate(self):
        """Kiểm tra cấu hình trước khi chạy (v6). Trả (errors, warnings).

        Khóa live 2 lớp: TRADE_MODE=live chỉ hợp lệ khi có API key VÀ
        LIVE_ACK đúng cụm xác nhận — tránh bật tiền thật do sửa nhầm .env.
        """
        errors, warnings = [], []
        if self.trade_mode == "live":
            if not self.has_api:
                errors.append("TRADE_MODE=live nhưng thiếu MEXC_API_KEY/MEXC_API_SECRET")
            if self.live_ack != LIVE_ACK_PHRASE:
                errors.append(
                    "TRADE_MODE=live nhưng chưa xác nhận rủi ro: đặt "
                    f"LIVE_ACK={LIVE_ACK_PHRASE} trong .env (chỉ đặt khi đã đạt "
                    "tiêu chí paper: ≥50 lệnh, PF ≥1.15, MaxDD ≤15%)")
        if not self.watchlist:
            errors.append("WATCHLIST trống")
        if self.risk_pct > 2:
            warnings.append(f"RISK_PCT={self.risk_pct}% khá cao (khuyến nghị 0.5%)")
        if self.leverage > 10:
            warnings.append(f"LEVERAGE={self.leverage}x cao — SL theo ATR vẫn giữ rủi ro % nhưng thanh lý gần hơn")
        if self.tg_token and not self.tg_chat_id:
            warnings.append("Có TG_BOT_TOKEN nhưng thiếu TG_CHAT_ID (chạy: python main.py --getchat)")
        if self.trade_mode == "live" and not self.has_tg:
            warnings.append("Live mà không có Telegram: cảnh báo watchdog chỉ hiện trên console")
        return errors, warnings

    @property
    def has_tg(self):
        return bool(self.tg_token and self.tg_chat_id)

    def summary(self):
        mask = lambda s: (s[:6] + "..." + s[-4:]) if len(s) > 12 else ("(đã có)" if s else "(TRỐNG)")
        lines = [
            f"Chế độ          : {self.trade_mode.upper()}"
            + ("" if self.trade_mode == "paper" else "  ⚠ LỆNH THẬT"),
            f"Tự động vào lệnh: {'BẬT' if self.auto_trade else 'TẮT'}",
            f"API key         : {mask(self.api_key)}",
            f"Telegram         : {'token ' + mask(self.tg_token) + ', chat ' + self.tg_chat_id if self.has_tg else '(không dùng)'}",
            f"Watchlist       : {', '.join(self.watchlist)}",
            f"Khung thời gian  : {self.timeframe} | quét {self.scan_interval:.0f}s",
            f"Rủi ro/lệnh     : {self.risk_pct}% | trần margin {self.max_margin_pct}% | max {self.max_concurrent} lệnh",
            f"Lỗ ngày tối đa  : {self.daily_max_loss_pct}% | nghỉ {self.cooldown_min:.0f} phút/gặp",
            f"Leverage         : {self.leverage}x {self.margin_mode} | SL {self.sl_atr}×ATR / TP {self.tp_atr}×ATR",
            f"Chiến lược       : {', '.join(self.strategies)} | đồng thuận ≥{min(self.min_agree, len(self.strategies))} "
            f"trong {self.confirm_window_min:.0f} phút mới vào lệnh",
            f"Phím tắt         : LONG {self.hotkeys['long']} | SHORT {self.hotkeys['short']} | "
            f"CLOSE {self.hotkeys['close']} | CLOSE-ALL {self.hotkeys['closeall']} | "
            f"AUTO {self.hotkeys['auto']} | STATUS {self.hotkeys['status']} | "
            f"ĐIỂM {self.hotkeys['score']} | TẠM DỪNG {self.hotkeys['pause']}",
            f"Đa khung         : {'M1/M3/M5 đánh chính + M15/M60/H4 bias, vào lệnh khi điểm ≥' + str(self.score_threshold) if self.mtf_mode else 'tắt (đơn khung ' + self.timeframe + ')'}",
            f"Sổ bóng          : {'BẬT (slot ' + self.shadow_slot_mode + ')' if self.shadow_enabled else 'TẮT'}"
            f" | ngược xu hướng bóng: {'BẬT' if self.counter_shadow_enabled else 'TẮT'}"
            f" | elite Min60 bóng: {'BẬT' if self.elite_shadow_enabled else 'TẮT'}"
            f" | funding guard: {self.funding_guard} | trailing: {self.trail_mode}",
        ]
        return "\n".join(lines)
