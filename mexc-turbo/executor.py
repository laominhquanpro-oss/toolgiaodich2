# -*- coding: utf-8 -*-
"""Điều phối giao dịch: vào/đóng lệnh (live hoặc paper), gắn SL/TP, giám sát, phản ứng sự kiện."""
import threading
import time

from decimal import Decimal, ROUND_DOWN

from mexc_api import ApiError
from strategy import atr as _atr
import journal


def fmt(x, dec=8):
    try:
        s = f"{float(x):.{dec}f}".rstrip("0").rstrip(".")
        if "." in s:
            i, d = s.split(".")
            return f"{int(i):,}.{d}"
        return f"{int(s):,}"
    except (ValueError, TypeError):
        return str(x)


class Executor:
    def __init__(self, cfg, client, risk, scanner, notify):
        self.cfg = cfg
        self.client = client
        self.risk = risk
        self.scanner = scanner
        self.notify = notify            # func(text) -> console + telegram

        self.lock = threading.RLock()
        self.mode = cfg.trade_mode      # 'paper' | 'live' (đổi runtime được)
        self.auto_on = cfg.auto_trade
        self.focus = cfg.focus_symbol
        self.position_mode = None       # 1=hedge, 2=oneway (query lúc khởi động)
        self._seq = 0

        self.tracked_plans = {}         # symbol -> số lần liên tiếp không thấy vị thế
        self._live_meta = {}            # symbol -> meta lệnh live (trailing + nhật ký)
        self.paper_positions = {}       # symbol -> dict
        self.last_prices = {}
        self._guard_ts = 0.0

    # ================= tiện ích =================
    @property
    def is_live(self):
        return self.mode == "live"

    def _next_oid(self):
        with self.lock:
            self._seq += 1
            n = self._seq
        return f"tt{int(time.time() * 1000)}{n}"[-24:]

    def _balance_for_sizing(self):
        if self.is_live:
            return self.client.balance_usdt()["available"]
        return self.risk.paper_balance

    def _count_open(self):
        if self.is_live:
            return len(self.client.get_positions())
        return len(self.paper_positions)

    def _positions_of(self, symbol):
        if self.is_live:
            return self.client.get_positions(symbol)
        p = self.paper_positions.get(symbol)
        return [self._paper_to_pos(p)] if p else []

    def _paper_to_pos(self, p):
        return {
            "symbol": p["symbol"],
            "holdVol": p["vol"],
            "positionType": 1 if p["dir"] == "long" else 2,
            "openType": p["open_type"],
            "holdAvgPrice": p["entry"],
            "leverage": p["lev"],
            "liquidatePrice": None,
            "positionId": 0,
            "_paper": p,
        }

    def _last_price(self, symbol, prefer=None):
        if prefer:
            return prefer
        if symbol in self.last_prices:
            return self.last_prices[symbol]
        k = self.scanner.get_klines(symbol, use_cache=True)
        return float(k["close"][-1])

    def _atr_from_klines(self, symbol):
        k = self.scanner.get_klines(symbol, use_cache=True)
        c = [float(x) for x in k["close"][:-1]]
        h = [float(x) for x in k["high"][:-1]]
        l = [float(x) for x in k["low"][:-1]]
        a = _atr(h, l, c, 14)
        return (a[-1] if a else 0.0), float(k["close"][-1])

    # ================= VÀO LỆNH =================
    def open(self, direction, symbol=None, vol=None, sig=None, source="manual"):
        """Trả về (ok: bool, text: str)."""
        symbol = symbol or self.focus
        direction = "long" if str(direction).lower().startswith("l") else "short"
        try:
            with self.lock:
                return self._open_locked(direction, symbol, vol, sig, source)
        except ApiError as e:
            return False, f"LỖI API khi vào lệnh {symbol}: {e}"
        except Exception as e:  # noqa: BLE001
            return False, f"LỖI {symbol}: {type(e).__name__}: {e}"

    def _open_locked(self, direction, symbol, vol, sig, source):
        cfg, risk = self.cfg, self.risk

        if self.is_live and not cfg.has_api:
            return False, "Thiếu MEXC_API_KEY/SECRET — dùng TRADE_MODE=paper hoặc bổ sung key"

        n_open = self._count_open()
        ok, why = risk.can_open(symbol, n_open)
        if not ok:
            return False, f"Bỏ qua {symbol}: {why}"

        # trần rủi ro danh mục: BTC/ETH/SOL tương quan cao, chặn dồn cùng hướng
        open_list = []
        if self.is_live:
            for p in self.client.get_positions():
                open_list.append({"direction": "long" if p["positionType"] == 1 else "short"})
        else:
            for _s, p in self.paper_positions.items():
                open_list.append({"direction": p["direction"]})
        ok, why = risk.can_open_portfolio(direction, open_list)
        if not ok:
            return False, f"Bỏ qua {symbol}: {why}"

        # đã có / đang có vị thế ngược -> đóng trước (đổi chiều)
        existing = self._positions_of(symbol)
        for pos in existing:
            d = "long" if pos["positionType"] == 1 else "short"
            if d == direction:
                return False, f"{symbol} đã có lệnh {direction} — không vào thêm"
        if existing:
            okc, txt = self._close_locked(symbol, quiet=True)
            if not okc:
                return False, f"{symbol}: không đóng được vị thế cũ ({txt}) — hủy vào lệnh"

        # giá + ATR
        if sig:
            entry, sl, tp = sig.entry, sig.sl, sig.tp
        else:
            atr_v, last = self._atr_from_klines(symbol)
            if atr_v <= 0:
                return False, f"{symbol}: không lấy được ATR"
            sl_dist = cfg.sl_atr * atr_v
            tp_gain = max(cfg.tp_atr * atr_v, cfg.min_rr * sl_dist)
            if direction == "long":
                sl = self.client.round_price(symbol, last - sl_dist)
                tp = self.client.round_price(symbol, last + tp_gain)
            else:
                sl = self.client.round_price(symbol, last + sl_dist)
                tp = self.client.round_price(symbol, last - tp_gain)
            entry = last

        # khối lượng theo % rủi ro
        balance = self._balance_for_sizing()
        # trần notional danh mục: tổng notional đang mở + lệnh mới ≤ 8× vốn
        try:
            open_notional = 0.0
            if self.is_live:
                for p in self.client.get_positions():
                    open_notional += float(p.get("holdVol") or 0) * self.client.contract_size(p["symbol"]) * float(p.get("holdAvgPrice") or entry)
            else:
                for _s, p in self.paper_positions.items():
                    open_notional += p["vol"] * p.get("cs", 1.0) * p["entry"]
            if open_notional >= balance * getattr(cfg, "max_portfolio_notional_x", 8.0):
                return False, f"Bỏ qua {symbol}: trần notional danh mục {cfg.max_portfolio_notional_x}× vốn đã đầy"
        except Exception:
            pass
        if vol is None:
            vol, margin, risk_amt = risk.size_vol(balance, entry, sl, symbol,
                                                  vol_factor=getattr(sig, "vol_factor", 1.0))
            if vol <= 0:
                return False, (
                    f"{symbol}: không đủ vốn cho kích thước tối thiểu "
                    f"(dư {fmt(balance,2)} USDT, rủi ro {risk.risk_pct}%, "
                    f"margin trần {cfg.max_margin_pct}%)"
                )
        else:
            vol = self.client.round_vol(symbol, vol)
            if vol < self.client.min_vol(symbol):
                return False, f"vol tối thiểu {self.client.min_vol(symbol)}"
            cs = self.client.contract_size(symbol)
            margin = vol * cs * entry / cfg.leverage
            risk_amt = abs(entry - sl) * vol * cs

        lev = min(cfg.leverage, int(self.client.contract(symbol).get("maxLeverage") or cfg.leverage))
        src_txt = {"auto": "AUTO", "tg": "TG", "hotkey": "PHÍM"}.get(source, source.upper())

        if not self.is_live:
            return self._paper_open(symbol, direction, vol, entry, sl, tp, lev, margin, risk_amt, src_txt, sig)

        return self._live_open(symbol, direction, vol, sl, tp, lev, margin, risk_amt, entry, src_txt, sig)

    # ---------- LIVE ----------
    def _live_open(self, symbol, direction, vol, sl, tp, lev, margin, risk_amt, entry_ref, src_txt, sig=None):
        cfg = self.cfg
        side = 1 if direction == "long" else 3   # 1 mở long, 3 mở short
        base = {
            "symbol": symbol,
            "vol": vol,
            "side": side,
            "type": cfg.market_order_type,
            "openType": cfg.open_type,
            "leverage": lev,
            "externalOid": self._next_oid(),
        }
        used_plan = False
        try:
            self.client.create_order({**base, "stopLossPrice": sl, "takeProfitPrice": tp,
                                      "lossTrend": 1, "profitTrend": 1})
        except ApiError as e:
            # một số TK/pair không nhận SL/TP gắn kèm -> thử không kèm SL/TP
            try:
                self.client.create_order(base)
                used_plan = True
            except ApiError as e2:
                return False, f"{symbol}: bị từ chối ({e2})"

        self.risk.mark_traded(symbol)

        # giá khớp thực tế (thử 2 lần, market khớp gần như tức thì)
        fill = entry_ref
        for _ in range(3):
            try:
                ps = self.client.get_positions(symbol)
                if ps:
                    fill = float(ps[0].get("holdAvgPrice") or fill)
                    break
            except Exception:
                pass
            time.sleep(0.25)

        plan_note = ""
        if used_plan:
            # lệnh đã vào nhưng chưa có TP/SL -> gắn bằng plan order
            ok_plan, plan_note = self._place_plan_fallback(symbol, direction, vol, sl, tp, lev)
            if not ok_plan:
                plan_note = ("⚠️ KHÔNG gắn được TP/SL tự động — VÀO APP ĐẶT SL NGAY! " + plan_note)

        self._live_meta[symbol] = {
            "dir": direction, "entry": fill, "sl": sl, "sl0": sl, "tp": tp,
            "vol": vol, "lev": lev, "used_plan": used_plan, "gone": 0,
            "atr": getattr(sig, "atr", 0.0) or abs(fill - sl) / 3.0,
            "by": getattr(sig, "by", "") or src_txt, "regime": getattr(sig, "regime", ""),
            "score": getattr(sig, "score", 0.0), "families": getattr(sig, "families", ""),
            "fam_scores": getattr(sig, "fam_scores", {}), "atr_pct": getattr(sig, "atr_pct", None),
            "funding_rate": getattr(sig, "funding_rate", None),
            "ts": time.time(), "ts_open": time.strftime("%Y-%m-%d %H:%M:%S"),
            "best_r": 0.0, "partial_done": False,
        }
        self.tracked_plans.setdefault(symbol, 0)

        txt = (
            f"{'🟢' if direction == 'long' else '🔴'} {direction.upper()} {symbol} [{src_txt}] LIVE\n"
            f"- giá vào ≈ {fmt(fill)} | vol {fmt(vol)} hd (≈ {fmt(vol * self.client.contract_size(symbol), 4)} coin)\n"
            f"- SL {fmt(sl)} (-{fmt(abs(fill - sl) / fill * 100, 2)}%) | "
            f"TP {fmt(tp)} (+{fmt(abs(tp - fill) / fill * 100, 2)}%)\n"
            f"- {lev}x {cfg.margin_mode} | margin ≈ {fmt(margin, 2)} USDT | rủi ro ≈ {fmt(risk_amt, 2)} USDT"
        )
        if plan_note:
            txt += "\n" + plan_note
        return True, txt

    def _place_plan_fallback(self, symbol, direction, vol, sl, tp, lev):
        cfg = self.cfg
        close_side = 4 if direction == "long" else 2   # 4 đóng long, 2 đóng short
        reduce = True if self.position_mode == 2 else None

        def _one(trigger, trig_type):
            req = {
                "symbol": symbol, "vol": vol, "leverage": lev, "side": close_side,
                "openType": cfg.open_type, "triggerPrice": trigger,
                "triggerType": trig_type, "executeCycle": 2, "orderType": 5,
                "trend": 1, "externalOid": self._next_oid(),
            }
            if reduce:
                req["reduceOnly"] = True
            try:
                return self.client.place_plan(req), ""
            except ApiError:
                if reduce:
                    req.pop("reduceOnly", None)
                    return self.client.place_plan(req), ""
                raise

        try:
            if direction == "long":
                _one(tp, 1); _one(sl, 2)
            else:
                _one(tp, 2); _one(sl, 1)
        except ApiError as e:
            return False, f"plan order lỗi: {e}"
        with self.lock:
            self.tracked_plans[symbol] = 0
        return True, "✓ đã gắn TP/SL bằng lệnh kích hoạt (7 ngày)"

    # ---------- PAPER ----------
    def _paper_open(self, symbol, direction, vol, entry, sl, tp, lev, margin, risk_amt, src_txt, sig=None):
        self.paper_positions[symbol] = {
            "symbol": symbol, "dir": direction, "vol": vol, "entry": entry,
            "sl": sl, "tp": tp, "lev": lev, "margin": margin,
            "open_type": self.cfg.open_type, "ts": time.time(), "src": src_txt,
            "cs": self.client.contract_size(symbol),
            "by": getattr(sig, "by", "") or src_txt,
            "regime": getattr(sig, "regime", ""),
            "score": getattr(sig, "score", 0.0),
            "families": getattr(sig, "families", ""),
            "fam_scores": getattr(sig, "fam_scores", {}),
            "atr_pct": getattr(sig, "atr_pct", None),
            "funding_rate": getattr(sig, "funding_rate", None),
            "ts_open": time.strftime("%Y-%m-%d %H:%M:%S"),
            "sl0": sl, "best_r": 0.0, "partial_done": False,
            "atr": getattr(sig, "atr", 0.0) or abs(entry - sl) / 3.0,
        }
        self.risk.mark_traded(symbol)
        txt = (
            f"{'🟢' if direction == 'long' else '🔴'} {direction.upper()} {symbol} [{src_txt}] PAPER\n"
            f"- giá vào {fmt(entry)} | vol {fmt(vol)} hd\n"
            f"- SL {fmt(sl)} | TP {fmt(tp)} | {lev}x {self.cfg.margin_mode} | "
            f"margin ≈ {fmt(margin, 2)} | rủi ro ≈ {fmt(risk_amt, 2)} USDT"
        )
        return True, txt

    # ================= ĐÓNG LỆNH =================
    def close(self, symbol=None, all_positions=False):
        try:
            with self.lock:
                if all_positions:
                    return self._close_all_locked()
                return self._close_locked(symbol or self.focus)
        except ApiError as e:
            return False, f"LỖI API khi đóng: {e}"
        except Exception as e:  # noqa: BLE001
            return False, f"LỖI đóng lệnh: {type(e).__name__}: {e}"

    def _close_locked(self, symbol, quiet=False):
        positions = self._positions_of(symbol)
        if not positions:
            if not quiet:
                return False, f"{symbol}: không có vị thế nào"
            return True, f"{symbol}: không có vị thế nào"

        results = []
        if self.is_live:
            # hủy TP/SL kích hoạt còn treo (nếu có) trước khi đóng
            if symbol in self.tracked_plans:
                try:
                    self.client.cancel_plan_all(symbol)
                except Exception:
                    pass
                self.tracked_plans.pop(symbol, None)
            for pos in positions:
                side = 4 if pos["positionType"] == 1 else 2   # 4 đóng long, 2 đóng short
                req = {
                    "symbol": symbol,
                    "vol": float(pos["holdVol"]),
                    "side": side,
                    "type": self.cfg.market_order_type,
                    "openType": int(pos.get("openType") or self.cfg.open_type),
                    "leverage": int(pos.get("leverage") or self.cfg.leverage),
                    "positionId": pos.get("positionId"),
                    "externalOid": self._next_oid(),
                }
                if self.position_mode == 2:
                    req["reduceOnly"] = True
                self.client.create_order(req)
                results.append(float(pos["holdVol"]))
            self.risk.mark_traded(symbol)
            meta = self._live_meta.pop(symbol, None)
            self.tracked_plans.pop(symbol, None)
            if meta:
                price = self._last_price(symbol) or meta["entry"]
                try:
                    cs = self.client.contract_size(symbol)
                except Exception:
                    cs = 1.0
                pnl = ((price - meta["entry"]) if meta["dir"] == "long" else (meta["entry"] - price)) * meta["vol"] * cs
                journal.record(symbol, meta["dir"], meta["entry"], price, meta["sl0"], meta["tp"], pnl,
                               "manual", by=meta.get("by", ""), regime=meta.get("regime", ""),
                               score=meta.get("score", 0.0), mode="live", vol=meta["vol"],
                               ts_open=meta.get("ts_open"), families=meta.get("families", ""),
                               fam_scores=meta.get("fam_scores", {}), atr_pct=meta.get("atr_pct"),
                               funding_rate=meta.get("funding_rate"), ts_open_epoch=meta.get("ts"))
            txt = f"✋ ĐÃ ĐÓNG {symbol} (LIVE) — {len(results)} vị thế, market"
        else:
            p = self.paper_positions.pop(symbol, None)
            if p is None:
                return (False, f"{symbol}: không có vị thế paper") if not quiet else (True, "")
            price = self._last_price(symbol)
            pnl = self._paper_pnl(p, price)
            self.risk.paper_balance += pnl
            journal.record(symbol, p["dir"], p["entry"], price, p["sl0"] if p.get("sl0") else p["sl"], p["tp"], pnl,
                           "manual", by=p.get("by", ""), regime=p.get("regime", ""),
                           score=p.get("score", 0.0), mode="paper", vol=p["vol"],
                           ts_open=p.get("ts_open"), families=p.get("families", ""),
                           fam_scores=p.get("fam_scores", {}), atr_pct=p.get("atr_pct"),
                           funding_rate=p.get("funding_rate"), ts_open_epoch=p.get("ts"))
            txt = (
                f"✋ ĐÃ ĐÓNG {symbol} (PAPER) @ {fmt(price)} — "
                f"{'LÃI' if pnl >= 0 else 'LỖI'} {fmt(abs(pnl), 2)} USDT "
                f"({fmt(pnl / max(p['margin'], 1e-9) * 100, 2)}% margin)"
            )
        if quiet:
            return True, txt
        return True, txt

    def _close_all_locked(self):
        if self.is_live:
            try:
                self.client.close_all_positions()
                for s in list(self.tracked_plans):
                    try:
                        self.client.cancel_plan_all(s)
                    except Exception:
                        pass
                self.tracked_plans.clear()
                return True, "🛑 ĐÃ ĐÓNG TẤT CẢ vị thế (LIVE)"
            except ApiError:
                pass
            closed, errs = 0, []
            for sym in [p["symbol"] for p in self.client.get_positions()]:
                ok, t = self._close_locked(sym, quiet=True)
                closed += 1 if ok else 0
                if not ok:
                    errs.append(t)
            return (True, f"🛑 Đã đóng {closed} vị thế") if not errs else (False, "; ".join(errs))
        syms = list(self.paper_positions)
        msgs = []
        for s in syms:
            ok, t = self._close_locked(s, quiet=True)
            if ok and t:
                msgs.append(t)
        if msgs:
            return True, "🛑 ĐÃ ĐÓNG TẤT CẢ (PAPER)\n" + "\n".join(msgs)
        return True, "🛑 Không có vị thế paper nào"

    @staticmethod
    def _paper_pnl(p, exit_price):
        cs = 1.0
        try:
            cs = float(p.get("_cs") or 1)
        except Exception:
            pass
        d = 1 if p["dir"] == "long" else -1
        # contract_size lấy từ vị thế đã lưu
        cs = p.get("cs") or cs
        return (exit_price - p["entry"]) * d * p["vol"] * cs

    # ================= GIÁM SÁT =================
    # ---------- trailing / hòa vốn (v5, mặc định TẮT — chỉ bật khi backtest thắng) ----------
    def _r_now(self, p, price):
        dist = abs(p["entry"] - (p.get("sl0") or p["sl"]))
        if dist <= 0:
            return 0.0
        return ((price - p["entry"]) / dist) if p["dir"] == "long" else ((p["entry"] - price) / dist)

    def _trail_new_sl(self, p, price):
        """SL mới theo TRAIL_MODE (chỉ siết về phía có lợi, không bao giờ nới). None = giữ nguyên."""
        mode = getattr(self.cfg, "trail_mode", "off")
        if mode == "off" or meta.get("adopted"):
            return None
        r = self._r_now(p, price)
        p["best_r"] = max(p.get("best_r", 0.0), r)
        new_sl = None
        if mode in ("be", "partial") and r >= getattr(self.cfg, "trail_be_r", 1.0):
            new_sl = p["entry"]
        if mode == "atr" and r >= getattr(self.cfg, "trail_atr_r", 1.5):
            atr = p.get("atr") or abs(p["entry"] - (p.get("sl0") or p["sl"])) / 3.0
            cand = price - self.cfg.trail_atr_mult * atr if p["dir"] == "long" else price + self.cfg.trail_atr_mult * atr
            # trailing ATR vẫn giữ sàn hòa vốn một khi đã qua 1R
            if r >= 1.0:
                cand = max(cand, p["entry"]) if p["dir"] == "long" else min(cand, p["entry"])
            new_sl = cand
        if new_sl is None:
            return None
        better = new_sl > p["sl"] if p["dir"] == "long" else new_sl < p["sl"]
        return new_sl if better else None

    def _live_trail(self, sym, meta, price):
        """Siết SL live bằng plan order bổ sung (chỉ dời về phía có lợi). Lỗi -> cảnh báo tay."""
        mode = getattr(self.cfg, "trail_mode", "off")
        if mode == "off" or meta.get("adopted"):
            return
        try:
            if mode == "partial" and not meta.get("partial_done") \
                    and self._r_now(meta, price) >= getattr(self.cfg, "trail_be_r", 1.0):
                half_vol = self.client.round_vol(sym, meta["vol"] / 2)
                if half_vol >= self.client.min_vol(sym):
                    side = 4 if meta["dir"] == "long" else 2
                    req = {"symbol": sym, "vol": half_vol, "side": side,
                           "type": self.cfg.market_order_type, "openType": self.cfg.open_type,
                           "leverage": meta["lev"], "externalOid": self._next_oid()}
                    if self.position_mode == 2:
                        req["reduceOnly"] = True
                    self.client.create_order(req)
                    meta["vol"] -= half_vol
                    meta["partial_done"] = True
                    self.notify(f"✂️ CHỐT 50% {sym} (LIVE) @ ≈{fmt(price)} — phần còn lại dời SL về hòa vốn")
            new_sl = self._trail_new_sl(meta, price)
            if new_sl is None:
                return
            new_sl = self.client.round_price(sym, new_sl)
            if meta.get("used_plan"):
                self.client.cancel_plan_all(sym)
                ok, note = self._place_plan_fallback(sym, meta["dir"], meta["vol"], new_sl, meta["tp"], meta["lev"])
            else:
                # SL/TP gắn kèm không sửa trực tiếp được: đặt plan SL bổ sung tại mức mới
                # (chạm trước SL cũ nên đóng vị thế ở mức tốt hơn).
                ok, note = self._place_plan_fallback(sym, meta["dir"], meta["vol"], new_sl, meta["tp"], meta["lev"])
            if ok:
                meta["sl"] = new_sl
                self.notify(f"🛡️ SL {sym} (LIVE) dời → {fmt(new_sl)} (trailing {mode})")
            else:
                self.notify(f"⚠️ Không dời được SL {sym} (LIVE): {note} — VÀO APP DỜI SL TAY TỚI {fmt(new_sl)}")
        except Exception as e:  # noqa: BLE001
            self.notify(f"⚠️ Trailing {sym} (LIVE) lỗi: {type(e).__name__}: {e} — kiểm tra SL trong app")

    def monitor(self, prices):
        """Gọi sau mỗi vòng quét: SL/TP paper, dọn plan order live, chặn lỗ ngày."""
        self.last_prices.update(prices)

        # --- paper: khớp SL/TP ---
        if not self.is_live:
            for sym, p in list(self.paper_positions.items()):
                price = prices.get(sym)
                if price is None:
                    try:
                        k = self.scanner.get_klines(sym, use_cache=True)
                        price = float(k["close"][-1])
                    except Exception:
                        continue
                # trailing / hòa vốn / chốt từng phần (paper)
                if getattr(self.cfg, "trail_mode", "off") == "partial" and not p.get("partial_done") \
                        and self._r_now(p, price) >= getattr(self.cfg, "trail_be_r", 1.0):
                    half = dict(p)
                    half_vol = p["vol"] / 2
                    half["vol"] = half_vol
                    pnl_half = self._paper_pnl(half, price)
                    with self.lock:
                        if sym in self.paper_positions:
                            p["vol"] -= half_vol
                            p["partial_done"] = True
                            p["sl"] = p["entry"]
                            self.risk.paper_balance += pnl_half
                    journal.record(sym, p["dir"], p["entry"], price, p.get("sl0") or p["sl"], p["tp"],
                                   pnl_half, "PARTIAL", by=p.get("by", ""), regime=p.get("regime", ""),
                                   score=p.get("score", 0.0), mode="paper", vol=half_vol,
                                   ts_open=p.get("ts_open"), families=p.get("families", ""),
                                   fam_scores=p.get("fam_scores", {}), atr_pct=p.get("atr_pct"),
                                   funding_rate=p.get("funding_rate"), ts_open_epoch=p.get("ts"))
                    self.notify(f"✂️ CHỐT 50% {sym} (PAPER) @ {fmt(price)} — lãi {fmt(pnl_half, 2)} USDT, SL dời về hòa vốn")
                else:
                    new_sl = self._trail_new_sl(p, price)
                    if new_sl is not None:
                        with self.lock:
                            if sym in self.paper_positions:
                                p["sl"] = new_sl
                        self.notify(f"🛡️ SL {sym} (PAPER) dời → {fmt(new_sl)} (trailing {self.cfg.trail_mode})")
                hit = None
                if p["dir"] == "long":
                    if price <= p["sl"]:
                        hit = ("BE" if p["sl"] == p["entry"] and p.get("sl0") != p["sl"] else "SL", p["sl"])
                    elif price >= p["tp"]:
                        hit = ("TP", p["tp"])
                else:
                    if price >= p["sl"]:
                        hit = ("BE" if p["sl"] == p["entry"] and p.get("sl0") != p["sl"] else "SL", p["sl"])
                    elif price <= p["tp"]:
                        hit = ("TP", p["tp"])
                if hit:
                    kind, lvl = hit
                    q = dict(p)
                    pnl = self._paper_pnl(q, lvl)
                    with self.lock:
                        if sym in self.paper_positions:
                            self.paper_positions.pop(sym)
                            self.risk.paper_balance += pnl
                        else:
                            continue
                    journal.record(sym, p["dir"], p["entry"], lvl, p.get("sl0") or p["sl"], p["tp"], pnl,
                                   kind, by=p.get("by", ""), regime=p.get("regime", ""),
                                   score=p.get("score", 0.0), mode="paper", vol=p["vol"],
                                   ts_open=p.get("ts_open"), families=p.get("families", ""),
                                   fam_scores=p.get("fam_scores", {}), atr_pct=p.get("atr_pct"),
                                   funding_rate=p.get("funding_rate"), ts_open_epoch=p.get("ts"))
                    self.notify(
                        f"{'🎯 TP' if kind == 'TP' else '🛑 SL'} {sym} (PAPER) @ {fmt(lvl)} — "
                        f"{'LÃI' if pnl >= 0 else 'LỖI'} {fmt(abs(pnl), 2)} USDT | "
                        f"dư {fmt(self.risk.paper_balance, 2)} USDT"
                    )
            return

        if not self.cfg.has_api:
            return

        # --- live: trailing + ghi nhật ký khi vị thế biến mất + dọn plan treo ---
        for sym in list(self.tracked_plans):
            try:
                ps = self.client.get_positions(sym)
            except Exception:
                continue
            meta = self._live_meta.get(sym)
            if ps:
                self.tracked_plans[sym] = 0
                if meta:
                    meta["gone"] = 0
                    price = prices.get(sym) or self._last_price(sym)
                    if price:
                        self._live_trail(sym, meta, price)
                continue
            self.tracked_plans[sym] = self.tracked_plans.get(sym, 0) + 1
            if self.tracked_plans[sym] >= 2:
                try:
                    self.client.cancel_plan_all(sym)
                except Exception:
                    pass
                self.tracked_plans.pop(sym, None)
                if meta:
                    self._live_meta.pop(sym, None)
                    price = prices.get(sym) or self.last_prices.get(sym) or meta["entry"]
                    # suy ra giá thoát: chạm TP/SL nào gần giá cuối hơn
                    if meta["dir"] == "long":
                        exit_p = meta["tp"] if price >= meta["tp"] else (meta["sl"] if price <= meta["sl"] else price)
                    else:
                        exit_p = meta["tp"] if price <= meta["tp"] else (meta["sl"] if price >= meta["sl"] else price)
                    reason = "TP" if exit_p == meta["tp"] else ("SL" if exit_p == meta["sl"] else "live-close")
                    try:
                        cs = self.client.contract_size(sym)
                    except Exception:
                        cs = 1.0
                    pnl = ((exit_p - meta["entry"]) if meta["dir"] == "long" else (meta["entry"] - exit_p)) * meta["vol"] * cs
                    journal.record(sym, meta["dir"], meta["entry"], exit_p, meta["sl0"], meta["tp"], pnl,
                                   reason, by=meta.get("by", ""), regime=meta.get("regime", ""),
                                   score=meta.get("score", 0.0), mode="live", vol=meta["vol"],
                                   ts_open=meta.get("ts_open"), families=meta.get("families", ""),
                                   fam_scores=meta.get("fam_scores", {}), atr_pct=meta.get("atr_pct"),
                                   funding_rate=meta.get("funding_rate"), ts_open_epoch=meta.get("ts"))
                    self.notify(f"ℹ️ Vị thế {sym} đã đóng ({reason}) — PnL ước tính {fmt(pnl, 2)} USDT, đã ghi nhật ký + hủy plan treo")
                else:
                    self.notify(f"ℹ️ Vị thế {sym} đã đóng (SL/TP kích hoạt hoặc bạn đóng tay) — đã hủy plan order treo")

        # --- chặn lỗ ngày ---
        now = time.time()
        if now - self._guard_ts >= 60:
            self._guard_ts = now
            try:
                eq = self.client.balance_usdt()["equity"]
                if self.risk.check_daily(eq) and self.auto_on:
                    self.auto_on = False
                    self.notify(
                        f"🛑 DỪNG GIAO DỊCH HÔM NAY — {self.risk.halt_reason}. "
                        f"Bật lại: /auto on (chỉ khi bạn chắc chắn)."
                    )
            except Exception:
                pass

    # ================= TRẠNG THÁI =================
    def toggle_auto(self):
        with self.lock:
            self.auto_on = not self.auto_on
            if self.auto_on and self.risk.halted:
                self.risk.clear_halt()
            st = "BẬT" if self.auto_on else "TẮT"
        return True, f"AUTO {st}" + (" (đã bỏ chặn lỗ ngày)" if self.auto_on else "")

    def reconcile_startup(self):
        """Đối chiếu vị thế sàn khi khởi động (v6): nhận quản lý vị thế đang mở.

        Vị thế mở từ phiên trước (tool tắt giữa chừng) được nạp vào _live_meta
        với cờ adopted để monitor ghi nhật ký khi đóng và watchdog không báo
        nhầm 'vị thế ngoài tool'. SL/TP gốc không đọc lại được từ sàn nên
        trailing không tự siết cho vị thế adopted (tránh dời SL sai).
        Trả về số vị thế đã nhận.
        """
        if self.mode != "live" or not self.cfg.has_api:
            return 0
        try:
            positions = self.client.get_positions()
        except Exception as e:  # noqa: BLE001
            self.notify(f"⚠️ Đối chiếu khởi động lỗi: {e}")
            return 0
        n = 0
        for p in positions:
            sym = p.get("symbol")
            if not sym or sym in self._live_meta:
                continue
            try:
                vol = float(p.get("holdVol") or 0)
                entry = float(p.get("holdAvgPrice") or p.get("openAvgPrice") or 0)
                ptype = int(p.get("positionType") or 1)  # 1 long, 2 short (MEXC)
                direction = "long" if ptype == 1 else "short"
                if vol <= 0 or entry <= 0:
                    continue
                self._live_meta[sym] = {
                    "dir": direction, "entry": entry, "sl": 0.0, "sl0": entry,
                    "tp": 0.0, "vol": vol, "lev": float(p.get("leverage") or self.cfg.leverage),
                    "used_plan": False, "by": "adopted-startup", "regime": "",
                    "score": 0.0, "ts_open": None, "ts": int(time.time()),
                    "families": "", "fam_scores": {}, "atr_pct": None,
                    "funding_rate": None, "best_r": 0.0, "partial_done": True,
                    "adopted": True, "gone": 0,
                }
                self.tracked_plans[sym] = 0
                n += 1
                self.notify(f"🔎 Đối chiếu khởi động: nhận quản lý vị thế {sym} {direction.upper()} "
                            f"vol {vol:g} @ {fmt(entry)} (mở từ phiên trước — trailing tắt cho vị thế này, "
                            f"hãy kiểm tra SL/TP trên app MEXC)")
            except Exception:
                continue
        return n

    def set_auto(self, on):
        with self.lock:
            self.auto_on = bool(on)
            if on and self.risk.halted:
                self.risk.clear_halt()
        return True, f"AUTO {'BẬT' if on else 'TẮT'}"

    def set_focus(self, symbol):
        symbol = symbol.strip().upper().replace("/", "_")
        if "_" not in symbol:
            symbol += "_USDT"
        try:
            self.client.contract(symbol)
        except Exception:
            return False, f"Không có contract {symbol} trên MEXC futures"
        with self.lock:
            self.focus = symbol
        return True, f"Cap lệnh nhanh (phím tắt): {symbol}"

    def set_mode(self, m):
        m = m.lower()
        if m not in ("paper", "live"):
            return False, "Dùng: /mode paper hoặc /mode live"
        if m == "live" and not self.cfg.has_api:
            return False, "Thiếu API key — chưa chuyển live được"
        with self.lock:
            self.mode = m
        warn = "\n⚠️ CHẾ ĐỘ LỆNH THẬT — rủi ro mất vốn!" if m == "live" else ""
        return True, f"Chế độ: {m.upper()}{warn}"

    def status_text(self):
        lines = [
            f"⚙️ MEXC TURBO | chế độ {self.mode.upper()} | AUTO {'BẬT' if self.auto_on else 'TẮT'}"
            f" | cap nhanh: {self.focus}",
        ]
        if self.risk.halted:
            lines.append(f"🛑 Đã dừng hôm nay: {self.risk.halt_reason}")
        bal = self._status_balance()
        if bal:
            lines.append(bal)
        pos = self.positions_text(short=True)
        lines.append(pos)
        return "\n".join(lines)

    def _status_balance(self):
        try:
            if self.is_live:
                b = self.client.balance_usdt()
                return f"💰 Equity {fmt(b['equity'], 2)} | khả dụng {fmt(b['available'], 2)} USDT | lỗ chưa chốt {fmt(b['unrealized'], 2)}"
            upnl = 0.0
            for sym, p in self.paper_positions.items():
                pr = self.last_prices.get(sym)
                if pr:
                    upnl += self._paper_pnl(dict(p), pr)
            return f"💰 PAPER balance {fmt(self.risk.paper_balance, 2)} | lãi/lỗ chưa chốt {fmt(upnl, 2)} USDT"
        except Exception as e:
            return f"💰 (không lấy được số dư: {e})"

    def positions_text(self, short=False):
        try:
            items = (list(self.paper_positions.values()) if not self.is_live
                     else self.client.get_positions())
        except Exception as e:
            return f"📋 (không lấy được vị thế: {e})"
        if not items:
            return "📋 Không có vị thế nào"
        if short:
            names = []
            for p in (items if isinstance(items, list) else []):
                if self.is_live:
                    d = "LONG" if p["positionType"] == 1 else "SHORT"
                    names.append(f"{p['symbol']} {d} {fmt(p['holdVol'])}")
                else:
                    names.append(f"{p['symbol']} {p['dir'].upper()} {fmt(p['vol'])}")
            return "📋 " + " | ".join(names)
        out = ["📋 Vị thế:"]
        for p in items:
            if self.is_live:
                d = "LONG" if p["positionType"] == 1 else "SHORT"
                pnl = p.get("unRealizedPnl", p.get("unrealizedPnl"))
                out.append(
                    f"- {p['symbol']} {d} vol {fmt(p['holdVol'])} @ {fmt(p.get('holdAvgPrice'))} "
                    f"| {p.get('leverage')}x | lỗ/chốt: {fmt(pnl, 2) if pnl is not None else '?'} "
                    f"| liq {fmt(p.get('liquidatePrice')) if p.get('liquidatePrice') else '-'}"
                )
            else:
                pr = self.last_prices.get(p["symbol"])
                pnl = self._paper_pnl(dict(p), pr) if pr else 0.0
                out.append(
                    f"- {p['symbol']} {p['dir'].upper()} vol {fmt(p['vol'])} @ {fmt(p['entry'])} "
                    f"| {p['lev']}x | SL {fmt(p['sl'])} TP {fmt(p['tp'])} "
                    f"| lỗ/chốt: {fmt(pnl, 2)}"
                )
        return "\n".join(out)
