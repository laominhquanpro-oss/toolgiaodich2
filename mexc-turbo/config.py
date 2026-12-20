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

        self.timeframe = _s("TIMEFRAME", "Min15")
        if self.timeframe not in _ALLOWED_TF:
            self.timeframe = "Min15"
        self.scan_interval = max(5.0, _f("SCAN_INTERVAL", 20.0))
        self.focus_symbol = _norm_symbol(_s("SYMBOL", "BTC_USDT"))

        # --- Quản trị rủi ro ---
        self.risk_pct = min(10.0, max(0.1, _f("RISK_PCT", 1.0)))
        self.max_margin_pct = min(100.0, max(5.0, _f("MAX_MARGIN_PCT", 40.0)))
        self.max_concurrent = max(1, _i("MAX_CONCURRENT", 3))
        self.daily_max_loss_pct = max(0.5, _f("DAILY_MAX_LOSS_PCT", 5.0))
        self.cooldown_min = max(0.0, _f("COOLDOWN_MIN", 15.0))
        self.leverage = min(500, max(1, _i("LEVERAGE", 5)))
        self.margin_mode = "cross" if _s("MARGIN_MODE", "isolated").lower() == "cross" else "isolated"
        self.sl_atr = max(0.3, _f("SL_ATR", 1.5))
        self.tp_atr = max(0.3, _f("TP_ATR", 2.4))
        self.min_rr = max(0.1, _f("MIN_RR", 1.3))

        # --- Đa chiến lược + đồng thuận + regime ---
        valid = ("ema", "breakout", "pullback", "macd", "supertrend",
                 "squeeze", "meanrev", "stoch")
        # Mặc định theo backtest 20/12/2026 (Min15): pullback+meanrev+supertrend+ema
        # cho PF cao nhất và ổn định nhất; các chiến lược còn lại bật qua .env khi muốn thử.
        raw_s = _s("STRATEGIES", "pullback,meanrev,supertrend,ema").lower()
        strat = [x.strip() for x in raw_s.split(",") if x.strip() in valid]
        self.strategies = strat or ["ema"]
        self.min_agree = max(1, _i("MIN_AGREE", 2))
        self.confirm_window_min = max(1.0, _f("CONFIRM_WINDOW_MIN", 15.0))
        # 1 chiến lược điểm >= ngưỡng này + regime khớp -> vào lệnh không cần chờ đồng thuận
        self.single_strong = min(100.0, max(50.0, _f("SINGLE_STRONG", 82.0)))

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
        }

    @property
    def open_type(self):
        """1 = isolated, 2 = cross (theo MEXC)."""
        return 1 if self.margin_mode == "isolated" else 2

    @property
    def has_api(self):
        return bool(self.api_key and self.api_secret)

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
            f"AUTO {self.hotkeys['auto']} | STATUS {self.hotkeys['status']}",
        ]
        return "\n".join(lines)
