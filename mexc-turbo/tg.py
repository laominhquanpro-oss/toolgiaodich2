# -*- coding: utf-8 -*-
"""Lớp Telegram: gửi thông báo + nhận lệnh (/long /short /close ...) qua Bot API."""
import time

import requests

API = "https://api.telegram.org/bot{token}/{method}"


class Telegram:
    def __init__(self, cfg):
        self.cfg = cfg
        self.token = cfg.tg_token
        self.chat_id = cfg.tg_chat_id
        self.offset = 0
        self.executor = None
        self._session = requests.Session()

    def bind(self, executor):
        self.executor = executor

    @property
    def enabled(self):
        return bool(self.token)

    # ---------------- gửi ----------------
    def _call(self, method, payload, timeout=20):
        if not self.token:
            return None
        url = API.format(token=self.token, method=method)
        try:
            r = self._session.post(url, json=payload, timeout=timeout)
            js = r.json()
            if not js.get("ok") and js.get("error_code") == 429:
                wait = float((js.get("parameters") or {}).get("retry_after", 3))
                time.sleep(wait)
                r = self._session.post(url, json=payload, timeout=timeout)
                js = r.json()
            return js
        except Exception:
            return None

    def send(self, text):
        """Gửi tới TG_CHAT_ID (nếu đã cấu hình)."""
        if not (self.token and self.chat_id and text):
            return False
        js = self._call("sendMessage", {
            "chat_id": self.chat_id,
            "text": str(text)[:4000],
            "disable_web_page_preview": True,
        })
        return bool(js and js.get("ok"))

    # ---------------- nhận ----------------
    def _get_updates(self):
        if not self.token:
            return []
        url = API.format(token=self.token, method="getUpdates")
        try:
            r = self._session.get(
                url, params={"timeout": 50, "offset": self.offset},
                timeout=58,
            )
            js = r.json()
        except Exception:
            time.sleep(2)
            return []
        if not js.get("ok"):
            time.sleep(2)
            return []
        updates = js.get("result") or []
        if updates:
            self.offset = updates[-1]["update_id"] + 1
        return updates

    def poll_loop(self):
        """Vòng lặp nhận lệnh — chạy trong thread riêng."""
        while True:
            for upd in self._get_updates():
                msg = upd.get("message") or upd.get("edited_message")
                if not msg:
                    continue
                chat = str((msg.get("chat") or {}).get("id", ""))
                text = (msg.get("text") or "").strip()
                if not text:
                    continue
                if self.chat_id and chat != str(self.chat_id):
                    print(f"[TG] bỏ qua lệnh từ chat lạ {chat}")
                    continue
                reply = self._dispatch(text)
                if reply:
                    self.send(reply)

    # ---------------- xử lý lệnh ----------------
    def _dispatch(self, text):
        ex = self.executor
        if ex is None:
            return "Hệ thống đang khởi tạo, thử lại sau."
        parts = text.split()
        cmd = parts[0].lower().lstrip("/")
        args = parts[1:]

        try:
            if cmd in ("start", "help", "h"):
                return (
                    "📖 LỆNH MEXC TURBO:\n"
                    "/status — trạng thái tổng quan\n"
                    "/pos — danh sách vị thế\n"
                    "/balance — số dư\n"
                    "/long [CAP] — mở LONG (mặc định cap đang chọn)\n"
                    "/short [CAP] — mở SHORT\n"
                    "/close [CAP|all] — đóng lệnh (mặc định cap đang chọn)\n"
                    "/auto on|off — bật/tắt tự động vào lệnh\n"
                    "/sym BTC_USDT — đổi cap lệnh nhanh (phím F1/F2)\n"
                    "/mode paper|live — đổi chế độ (cẩn thận live!)\n"
                    "/risk 1.5 — đặt % rủi ro mỗi lệnh\n"
                    "/help — hiển thị lại bảng này\n"
                    f"Phím tắt PC: {self.cfg.hotkeys['long']} LONG | "
                    f"{self.cfg.hotkeys['short']} SHORT | {self.cfg.hotkeys['close']} ĐÓNG | "
                    f"{self.cfg.hotkeys['closeall']} ĐÓNG TẤT | {self.cfg.hotkeys['auto']} AUTO | "
                    f"{self.cfg.hotkeys['status']} STATUS"
                )
            if cmd == "status":
                return ex.status_text()
            if cmd in ("pos", "positions"):
                return ex.positions_text()
            if cmd in ("balance", "bal"):
                return ex._status_balance()
            if cmd in ("long", "short"):
                sym = args[0] if args else None
                vol = float(args[1]) if len(args) > 1 else None
                ok, t = ex.open(cmd, symbol=sym, vol=vol, source="tg")
                return ("✅ " if ok else "⛔ ") + t
            if cmd == "close":
                if not args or args[0].lower() in ("all", "tat", "tatca"):
                    ok, t = ex.close(all_positions=True)
                else:
                    ok, t = ex.close(symbol=args[0])
                return ("✅ " if ok else "⛔ ") + t
            if cmd == "auto":
                if not args:
                    return f"AUTO đang {'BẬT' if ex.auto_on else 'TẮT'}"
                on = args[0].lower() in ("on", "1", "bat", "true")
                _, t = ex.set_auto(on)
                return "✅ " + t
            if cmd in ("sym", "symbol", "cap"):
                if not args:
                    return f"Cap lệnh nhanh: {ex.focus}"
                ok, t = ex.set_focus(args[0])
                return ("✅ " if ok else "⛔ ") + t
            if cmd == "mode":
                if not args:
                    return f"Chế độ hiện tại: {ex.mode.upper()}"
                ok, t = ex.set_mode(args[0])
                return ("✅ " if ok else "⛔ ") + t
            if cmd == "risk":
                if not args:
                    return f"Rủi ro mỗi lệnh: {ex.risk.risk_pct}%"
                v = float(args[0])
                if not (0.1 <= v <= 10):
                    return "⛔ Rủi ro trong khoảng 0.1–10 (%)"
                ex.risk.risk_pct = v
                return f"✅ Rủi ro mỗi lệnh: {v}%"
            return "❓ Lệnh không rõ — gõ /help"
        except ValueError:
            return "⛔ Sai định dạng tham số — xem /help"
        except Exception as e:  # noqa: BLE001
            return f"⛔ Lỗi xử lý lệnh: {type(e).__name__}: {e}"


def get_chat_id_once(token, wait=90):
    """Dùng cho --getchat: chờ bạn nhắn cho bot rồi in chat id."""
    sess = requests.Session()
    url = API.format(token=token, method="getUpdates")
    deadline = time.time() + wait
    offset = 0
    while time.time() < deadline:
        try:
            r = sess.get(url, params={"timeout": 30, "offset": offset}, timeout=35)
            js = r.json()
        except Exception:
            time.sleep(1)
            continue
        if not js.get("ok"):
            print("Lỗi Bot API:", js)
            return None
        for upd in js.get("result") or []:
            offset = upd["update_id"] + 1
            msg = upd.get("message") or {}
            chat = (msg.get("chat") or {}).get("id")
            if chat:
                return str(chat)
        print("  ...đang chờ bạn nhắn tin cho bot ...")
    return None
