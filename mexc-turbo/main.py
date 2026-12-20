# -*- coding: utf-8 -*-
"""
MEXC TURBO — tool giao dịch futures MEXC
  • Tự quét tín hiệu (EMA9/21 + RSI + ATR) và tự vào lệnh
  • Phím tắt Windows vào/đóng lệnh trong ~0.2s
  • Điều khiển & nhận thông báo qua Telegram
  • Quản trị rủi ro: % rủi ro/lệnh, trần lỗ ngày, cooldown, tối đa N lệnh

Chạy:  python main.py          (bình thường)
       python main.py --check  (kiểm tra cấu hình + kết nối, không lệnh thật)
       python main.py --getchat (lấy Telegram Chat ID)
"""
import argparse
import logging
import logging.handlers
import os
import sys
import threading
import time

from config import Config, VERSION
from mexc_api import MexcClient, ApiError
import strategy as st
from risk import RiskManager
from executor import Executor, fmt
from tg import Telegram, get_chat_id_once
import hotkeys as HK


# ---------------------------------------------------------------- helpers
def setup_logging():
    """Log xoay vòng logs/tool.log (5MB × 5 file) + console (v6 production)."""
    log = logging.getLogger("mexc_turbo")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    try:
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
        os.makedirs(d, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            os.path.join(d, "tool.log"), maxBytes=5 * 1024 * 1024,
            backupCount=5, encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except Exception:
        pass
    return log


LOG = setup_logging()


def fmt_signal(s):
    risk_pct = abs(s.entry - s.sl) / s.entry * 100
    reward_pct = abs(s.tp - s.entry) / s.entry * 100
    rr = reward_pct / risk_pct if risk_pct > 0 else 0
    return (
        f"{'🟢 LONG' if s.direction == 'long' else '🔴 SHORT'} {s.symbol} ({s.timeframe})"
        f"{'' if not s.by else ' | ⚖️ đồng thuận ' + s.by}\n"
        f"- giá ≈ {fmt(s.entry)} | ATR {fmt(s.atr)} | RSI {s.rsi:.0f}\n"
        f"- SL {fmt(s.sl)} (-{risk_pct:.2f}%) | TP {fmt(s.tp)} (+{reward_pct:.2f}%) | RR {rr:.1f}"
    )


_EXPECTED = ("cooldown", "đã đủ", "đã có lệnh", "ĐÃ DỪNG", "không có vị thế")


def _expected_skip(txt):
    return any(k in txt for k in _EXPECTED)


def _heartbeat(cfg, executor, state, last_ok, err_streak):
    try:
        import json as _json
        import os as _os
        path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "heartbeat.json")
        n_open = len(getattr(executor, "paper_positions", {}) or {}) + len(getattr(executor, "_live_meta", {}) or {})
        with open(path, "w", encoding="utf-8") as f:
            _json.dump({"ts": time.time(), "mode": executor.mode, "auto": executor.auto_on,
                        "paused": bool(state.get("paused")), "n_open": n_open,
                        "last_feed_ok": last_ok, "err_streak": err_streak}, f)
    except Exception:
        pass


def scanner_loop(cfg, scanner, executor, risk, notify, state=None):
    """Vòng quét chính: tìm tín hiệu -> vào lệnh (AUTO) -> giám sát SL/TP + chặn lỗ ngày.

    Watchdog v5: feed giá cũ >90s cấm mở lệnh mới; mất feed > WATCHDOG_ALERT_MIN phút
    hoặc 3 vòng lỗi liên tiếp -> tắt AUTO (halt, chờ người bật lại bằng F5//auto on),
    cảnh báo lặp mỗi phút khi còn lệnh live. Không tự đóng lệnh khi mất mạng.
    """
    state = state if state is not None else {"paused": False}
    last_ok = time.time()
    err_streak = 0
    last_alert = 0.0
    halted_by_watchdog = False
    while True:
        t0 = time.time()
        feed_ok = False
        try:
            events = [] if state.get("paused") else scanner.scan(cfg.watchlist)

            prices = {}
            for sym in cfg.watchlist:
                k = scanner.cache.get(sym, cfg.timeframe)
                if k:
                    prices[sym] = float(k["close"][-1])
            if state.get("paused"):
                feed_ok = True
                last_ok = time.time()
            elif prices or events:
                feed_ok = True
                last_ok = time.time()
                err_streak = 0
            stale = time.time() - last_ok
            block_new = stale > 90
            if (stale > getattr(cfg, "watchdog_alert_min", 5.0) * 60 or err_streak >= 3) and not halted_by_watchdog:
                halted_by_watchdog = True
                if executor.auto_on:
                    executor.auto_on = False
                n_live = len(getattr(executor, "_live_meta", {}) or {})
                notify(f"🚨 WATCHDOG: mất feed/API {stale / 60:.1f} phút (lỗi liên tiếp {err_streak}) — "
                       f"đã TẮT AUTO. {'Đang có ' + str(n_live) + ' lệnh LIVE: VÀO APP MEXC KIỂM TRA/ĐÓNG TAY nếu cần. ' if n_live else ''}"
                       f"Xem SU-CO.md. Bật lại AUTO bằng F5 khi mạng ổn định.")
            if halted_by_watchdog and feed_ok and stale <= 90:
                halted_by_watchdog = False
                notify("✅ WATCHDOG: feed đã trở lại. AUTO vẫn TẮT — bấm F5 hoặc /auto on để bật lại khi bạn sẵn sàng.")
            if halted_by_watchdog and time.time() - last_alert > 60:
                last_alert = time.time()
                n_live = len(getattr(executor, "_live_meta", {}) or {})
                if n_live:
                    notify(f"🚨 WATCHDOG nhắc lại: vẫn mất feed {stale / 60:.1f} phút, còn {n_live} lệnh LIVE — kiểm tra app MEXC ngay.")
            _heartbeat(cfg, executor, state, last_ok, err_streak)

            for ev in events:
                if ev[0] == "vote":
                    _, vsym, vdir, vname, agree, need = ev
                    print(f"[phiếu] {vsym} {vdir.upper()} ← '{vname}' ({agree}/{need})")
                    continue
                if ev[0] == "score":
                    _, ssym, sdir, sscore, sth = ev
                    if sscore >= sth - 10:
                        print(f"[điểm] {ssym} {sdir.upper()} {sscore}/100 (ngưỡng {sth})")
                    continue
                s = ev[1]
                first = not risk.signal_recent(s.symbol)
                if first:
                    risk.mark_signal(s.symbol)
                if executor.auto_on and block_new:
                    if first:
                        notify(f"⛔ Bỏ qua {s.symbol}: feed giá cũ {stale:.0f}s (>90s) — watchdog cấm mở lệnh mới")
                elif executor.auto_on:
                    ok, txt = executor.open(
                        direction=s.direction, symbol=s.symbol, sig=s, source="auto"
                    )
                    if ok:
                        notify("🤖 " + txt)
                    elif first and not _expected_skip(txt):
                        notify("⛔ " + txt)
                elif first:
                    notify(
                        "📡 ĐỒNG THUẬN (AUTO đang tắt — bấm phím hoặc /long):\n"
                        + fmt_signal(s)
                    )

            executor.monitor(prices)
            # đối chiếu vị thế sàn vs meta nội bộ mỗi vòng live (reconciliation nhẹ)
            if executor.is_live and cfg.has_api:
                try:
                    exch = {p["symbol"] for p in executor.client.get_positions()}
                    meta_syms = set(getattr(executor, "_live_meta", {}) or {})
                    extra = exch - meta_syms
                    if extra and time.time() - last_alert > 300:
                        last_alert = time.time()
                        notify(f"⚠️ Đối chiếu: sàn có vị thế {', '.join(sorted(extra))} mà tool không quản lý "
                               f"(mở tay/ngoài tool?) — tool sẽ không trailing/ghi nhật ký cho các vị thế này.")
                except Exception:
                    err_streak += 1
        except Exception as e:  # noqa: BLE001
            err_streak += 1
            print(f"[quét] {type(e).__name__}: {e}")

        dt = time.time() - t0
        time.sleep(max(1.0, cfg.scan_interval - dt))


# ---------------------------------------------------------------- --check
def run_check(cfg, client, scanner, risk, executor, tg):
    fails = []

    def item(name, ok, note=""):
        mark = "✅" if ok else "❌"
        print(f"{mark} {name}" + (f" — {note}" if note else ""))
        if not ok:
            fails.append(name)

    print("=" * 62)
    print("KIỂM TRA MEXC TURBO (--check) — không đặt lệnh thật nào")
    print("=" * 62)
    print(cfg.summary())
    print("-" * 62)

    # 0) cấu hình + đồng hồ (v6)
    errors, warnings = cfg.validate()
    item("Cấu hình hợp lệ (khóa live 2 lớp)", not errors,
         "; ".join(errors) if errors else ("; ".join(warnings) if warnings else "OK"))
    try:
        skew = client.clock_skew_s()
        item("Đồng hồ máy khớp MEXC", abs(skew) <= 10,
             f"lệch {skew:+.1f} giây" + ("" if abs(skew) <= 10 else " — bật đặt giờ tự động"))
    except Exception as e:  # noqa: BLE001
        item("Đồng hồ máy khớp MEXC", False, str(e))

    # 1) API công khai
    price = None
    try:
        k = client.get_klines(cfg.focus_symbol, cfg.timeframe, limit=150)
        price = float(k["close"][-1])
        item("Dữ liệu thị trường MEXC (công khai)", True,
             f"{cfg.focus_symbol} ≈ {fmt(price)}")
    except Exception as e:  # noqa: BLE001
        item("Dữ liệu thị trường MEXC (công khai)", False, str(e))

    # 2) thông tin contract
    try:
        c = client.contract(cfg.focus_symbol)
        note = (f"priceUnit {c.get('priceUnit')} | volScale {c.get('volScale')} | "
                f"minVol {c.get('minVol')} | contractSize {c.get('contractSize')} | "
                f"maxLev {c.get('maxLeverage')}x")
        item("Thông tin contract", bool(c.get("apiAllowed", True)), note)
        if not c.get("apiAllowed", True):
            print("   ⚠️ Cặp này không cho giao dịch qua API — hãy chọn cặp khác.")
    except Exception as e:  # noqa: BLE001
        item("Thông tin contract", False, str(e))

    # 3) chiến lược (đa chiến lược + đồng thuận)
    try:
        if getattr(cfg, "mtf_mode", False):
            info = scanner.score_of(cfg.focus_symbol)
            if info is None:
                item("Điểm đa khung M1/M3/M5", False, "không lấy được dữ liệu đa khung")
            else:
                _bias_txt = ", ".join("{} {}".format(k, v["name"])
                                      for k, v in info["bias_regimes"].items())
                print(f"     • bias khung lớn (M15/M60/H4): {info['bias']:+.0f} "
                      f"({_bias_txt})")
                for d in ("long", "short"):
                    sd = info["scored"].get(d)
                    if sd:
                        print(f"     • điểm {d.upper()}: {sd['score']}/100 "
                              f"(chiến lược {sd['strat']}, họ {len(sd['families'])}, bias {sd['bias_c']:.0f}) "
                              f"← {', '.join(sd['names'][:4])}")
                    else:
                        print(f"     • điểm {d.upper()}: 0/100 (chưa có tín hiệu)")
                best = max((sd["score"] for sd in info["scored"].values()), default=0)
                item("Điểm đa khung M1/M3/M5", True,
                     f"điểm cao nhất {best}/100 — ngưỡng vào lệnh {cfg.score_threshold}"
                     + (" → ĐỦ ĐIỂM VÀO LỆNH" if best >= cfg.score_threshold else " → chưa đủ điểm"))
        rows = scanner.report(cfg.focus_symbol)
        if rows is None:
            item("Chiến lược tính toán", False, "không lấy được nến")
        else:
            need = cfg.min_agree
            import strategies_lib as _lib
            fams = {"long": set(), "short": set()}
            names = {"long": [], "short": []}
            for name, d, diag in rows:
                print(f"     • {name:<24} {'✅ ' + d.upper() if d else '—      '} {diag}")
                if d and name in _lib.REGISTRY:
                    fams[d].add(_lib.REGISTRY[name]["family"])
                    names[d].append(name)
            best = max(len(v) for v in fams.values())
            if best >= need:
                dirs = [k for k, v in fams.items() if len(v) >= need]
                item("Chiến lược (100 chiến lược × họ)", True,
                     f"🟢 ĐỒNG THUẬN {len(fams[dirs[0]])}/{need} họ: {', '.join(names[dirs[0]])}"
                     f" → {dirs[0].upper()} (sẽ vào lệnh nếu AUTO bật)")
            else:
                item("Chiến lược (100 chiến lược × họ)", True,
                     f"chưa đủ đồng thuận họ (đang {best}/{need} họ — xem tab Chiến lược trên dashboard)")
    except Exception as e:  # noqa: BLE001
        item("Chiến lược (đa chiến lược)", False, str(e))

    # 4) API key + ký lệnh
    if cfg.has_api:
        try:
            b = client.balance_usdt()
            item("Ký API (đọc số dư)", True,
                 f"equity {fmt(b['equity'], 2)} USDT")
        except Exception as e:  # noqa: BLE001
            item("Ký API (đọc số dư)", False, str(e))
            print("   Gợi ý: đồng hồ máy lệch >10s? key hết hạn 90 ngày? sai quyền Futures?")
        try:
            pm = client.get_position_mode()
            item("Chế độ vị thế", pm in (1, 2),
                 {1: "hedge (chữ V)", 2: "oneway (1 chiều)"}.get(pm, f"mã {pm}"))
        except Exception as e:  # noqa: BLE001
            item("Chế độ vị thế", False, str(e))
    else:
        item("API key MEXC", cfg.trade_mode == "paper",
             "chưa có (chỉ chạy được TRADE_MODE=paper)"
             if cfg.trade_mode == "paper" else "live bắt buộc phải có key!")

    # 5) Telegram
    if tg.enabled and cfg.tg_chat_id:
        sent = tg.send("🔧 MEXC TURBO — kiểm tra kết nối Telegram OK ✅")
        item("Gửi tin Telegram", sent, "hãy kiểm tra hộp thoại bot")
    else:
        print("⏭️ Bỏ qua Telegram (chưa cấu hình TG_BOT_TOKEN / TG_CHAT_ID)")

    # 6) vòng lệnh paper (mô phỏng, không thật)
    try:
        saved = executor.mode
        executor.mode = "paper"
        risk.paper_balance = cfg.paper_balance
        risk.halted = False
        risk.trade_cd.clear()
        ok1, t1 = executor.open("long", symbol=cfg.focus_symbol, source="check")
        ok2, t2 = (executor.close(symbol=cfg.focus_symbol) if ok1 else (False, ""))
        executor.mode = saved
        item("Vòng lệnh mô phỏng (paper round-trip)", bool(ok1 and ok2),
             (t1.splitlines()[0] + " → " + (t2 if isinstance(t2, str) else ""))[:120])
        if ok1:
            print("   " + (t1.replace("\n", "\n   ")))
            if ok2:
                print("   " + str(t2).replace("\n", "\n   "))
    except Exception as e:  # noqa: BLE001
        item("Vòng lệnh mô phỏng (paper round-trip)", False, str(e))

    print("-" * 62)
    if fails:
        print(f"KẾT QUẢ: {len(fails)} mục lỗi -> {', '.join(fails)}")
        sys.exit(1)
    print("KẾT QUẢ: tất cả ✅ — sẵn sàng chạy  python main.py")


# ---------------------------------------------------------------- --getchat
def run_getchat(cfg):
    if not cfg.tg_token:
        print("❌ Thiếu TG_BOT_TOKEN trong .env")
        return
    print("👉 Mở Telegram -> nhắn bất cứ tin nào cho bot của bạn (vd: /hello) ...")
    cid = get_chat_id_once(cfg.tg_token, wait=120)
    if cid:
        print(f"✅ TG_CHAT_ID={cid}")
        print("   -> bỏ dòng này vào file .env rồi chạy lại tool.")
    else:
        print("❌ Không nhận được tin nhắn. Kiểm tra token / thử lại.")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="MEXC TURBO - futures trading tool")
    ap.add_argument("--check", action="store_true", help="kiểm tra cấu hình & kết nối")
    ap.add_argument("--getchat", action="store_true", help="lấy Telegram chat id")
    ap.add_argument("--no-dashboard", action="store_true", help="không bật dashboard web local")
    args = ap.parse_args()

    cfg = Config()

    if args.getchat:
        run_getchat(cfg)
        return

    client = MexcClient(cfg.api_key, cfg.api_secret)
    scanner = st.Scanner(cfg, client)
    risk = RiskManager(cfg, client)
    tg = Telegram(cfg)

    def notify(text):
        print(f"[{time.strftime('%H:%M:%S')}] {text}")
        LOG.info(text.replace("\n", " | "))
        if tg.enabled and cfg.tg_chat_id:
            tg.send(text)

    executor = Executor(cfg, client, risk, scanner, notify)
    tg.bind(executor)

    if args.check:
        run_check(cfg, client, scanner, risk, executor, tg)
        return

    errors, warnings = cfg.validate()
    for w in warnings:
        print(f"⚠️ {w}")
        LOG.warning(w)
    if errors:
        for e in errors:
            print(f"❌ {e}")
            LOG.error(e)
        print("   -> sửa .env (hoặc tab Cài đặt) rồi chạy lại. TRADE_MODE=paper để luyện tập an toàn.")
        sys.exit(1)

    # lệch đồng hồ: chữ ký API chết nếu máy lệch quá ~10 giây so với sàn
    try:
        skew = client.clock_skew_s()
        print(f"🕐 Lệch đồng hồ so với MEXC: {skew:+.1f} giây")
        LOG.info("clock skew %.1fs", skew)
        if abs(skew) > 10:
            msg = "Đồng hồ máy lệch quá 10 giây — bật 'Đặt giờ tự động' trong Windows rồi chạy lại."
            if cfg.trade_mode == "live":
                print(f"❌ {msg}")
                sys.exit(1)
            print(f"⚠️ {msg}")
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ Không kiểm tra được đồng hồ: {e}")

    # xác định chế độ vị thế (hedge/oneway) để đóng lệnh & plan order đúng
    if cfg.has_api:
        if cfg.position_mode in ("oneway", "hedge"):
            executor.position_mode = 2 if cfg.position_mode == "oneway" else 1
        else:
            try:
                executor.position_mode = client.get_position_mode()
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ Không đọc được position mode ({e}) — dùng mặc định tài khoản.")
        try:
            risk.begin_day(client.balance_usdt()["equity"])
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ Không lấy được số dư đầu ngày: {e}")
    elif cfg.trade_mode == "paper":
        risk.begin_day(cfg.paper_balance)

    if cfg.trade_mode == "live":
        executor.reconcile_startup()
        print("⚠️ CHẾ ĐỘ LIVE — tiền thật. Tool sẽ đếm ngược 10 giây, Ctrl+C để hủy...")
        for _i in range(10, 0, -1):
            print(f"   bắt đầu sau {_i} giây...", end="\r")
            time.sleep(1)
        print()

    # các thread nền
    state = {"paused": False}
    threading.Thread(
        target=scanner_loop, args=(cfg, scanner, executor, risk, notify, state), daemon=True
    ).start()

    if tg.enabled and cfg.tg_chat_id:
        threading.Thread(target=tg.poll_loop, daemon=True).start()
    elif tg.enabled and not cfg.tg_chat_id:
        print("⚠️ Có TG_BOT_TOKEN nhưng thiếu TG_CHAT_ID — chạy:  python main.py --getchat")

    hk_ok, hk_msg = HK.register(cfg, executor, notify, scanner=scanner, state=state)
    print(("✅ " if hk_ok else "⚠️ ") + hk_msg)

    if not args.no_dashboard:
        try:
            import dashboard
            dashboard.start(cfg=cfg, executor=executor, scanner=scanner, open_browser=True)
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ Không bật được dashboard: {e}")

    notify(
        "🚀 MEXC TURBO đã chạy\n" + cfg.summary()
        + ("\nNhắn /help cho bot Telegram để xem lệnh." if tg.enabled else "")
    )

    # main thread: giữ hotkey sống (Ctrl+C để thoát)
    HK.wait_foreground()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nĐã thoát.")
