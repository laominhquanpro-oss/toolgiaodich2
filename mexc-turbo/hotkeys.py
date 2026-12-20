# -*- coding: utf-8 -*-
"""Phím tắt Windows: bấm phím -> vào/đóng lệnh ngay (thread riêng, không block hook)."""
import threading


def _fire(fn):
    def _handler(_event):
        threading.Thread(target=_safe, args=(fn,), daemon=True).start()
    return _handler


def _safe(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(f"[phím tắt] lỗi: {e}")


def register(cfg, executor, notify):
    """
    Đăng ký phím tắt. Trả về (ok: bool, message: str).
    Cần cài thư viện `keyboard`; trên Windows đôi khi phải chạy Administrator.
    """
    try:
        import keyboard
    except ImportError:
        return False, "Chưa cài thư viện `keyboard` (pip install keyboard) — bỏ qua phím tắt, dùng Telegram thay thế."

    hk = cfg.hotkeys

    def do_open(direction):
        def _h():
            ok, t = executor.open(direction, source="hotkey")
            notify(("✅ " if ok else "⛔ ") + t)
        return _h

    def do_close():
        def _h():
            ok, t = executor.close()
            notify(("✅ " if ok else "⛔ ") + t)
        return _h

    def do_close_all():
        def _h():
            ok, t = executor.close(all_positions=True)
            notify(("✅ " if ok else "⛔ ") + t)
        return _h

    def do_auto():
        def _h():
            _, t = executor.toggle_auto()
            notify("⚡ " + t)
        return _h

    def do_status():
        def _h():
            notify(executor.status_text())
        return _h

    pairs = [
        (hk["long"], do_open("long")),
        (hk["short"], do_open("short")),
        (hk["close"], do_close()),
        (hk["closeall"], do_close_all()),
        (hk["auto"], do_auto()),
        (hk["status"], do_status()),
    ]
    registered = []
    try:
        for key, handler in pairs:
            keyboard.on_press_key(key, _fire(handler), suppress=False)
            registered.append(key)
    except Exception as e:  # noqa: BLE001
        return False, f"Không đăng ký được phím tắt: {e}"
    return True, "Phím tắt: " + " | ".join(f"{k}" for k in registered)


def wait_foreground():
    """Giữ main thread sống (để bắt Ctrl+C)."""
    import time
    print("Đang chạy... bấm Ctrl+C để thoát.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nĐã thoát.")
