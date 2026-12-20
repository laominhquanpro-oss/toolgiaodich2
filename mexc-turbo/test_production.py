# -*- coding: utf-8 -*-
"""Test v6 production: khóa live, retry API, health, cú pháp Python 3.9+."""
import ast
import glob
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
import mexc_api

fails = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


def make_cfg(env):
    old = dict(os.environ)
    os.environ.update(env)
    try:
        return C.Config()
    finally:
        os.environ.clear()
        os.environ.update(old)


# khóa live 2 lớp
cfg = make_cfg({"TRADE_MODE": "live", "MEXC_API_KEY": "k", "MEXC_API_SECRET": "s", "LIVE_ACK": ""})
err, _ = cfg.validate()
check("live thiếu LIVE_ACK -> lỗi", any("LIVE_ACK" in e for e in err))
cfg = make_cfg({"TRADE_MODE": "live", "MEXC_API_KEY": "k", "MEXC_API_SECRET": "s",
                "LIVE_ACK": C.LIVE_ACK_PHRASE})
err, _ = cfg.validate()
check("live đủ 2 lớp -> hợp lệ", err == [])
cfg = make_cfg({"TRADE_MODE": "paper"})
err, _ = cfg.validate()
check("paper không cần LIVE_ACK", err == [])
check("VERSION 6.0", C.VERSION == "6.0")

# retry GET: 429 hai lần rồi 200; POST không thử lại
class FakeResp:
    def __init__(self, code):
        self.status_code = code

class FakeSess:
    def __init__(self, codes):
        self.codes = list(codes)
        self.calls = 0
        self.headers = {}

    def get(self, url, headers=None, timeout=None):
        self.calls += 1
        return FakeResp(self.codes.pop(0))

    def request(self, method, url, headers=None, data=None, timeout=None):
        self.calls += 1
        r = FakeResp(200)
        r.json = lambda: {"success": True, "data": {"ok": 1}}
        return r

client = mexc_api.MexcClient("k", "s")
client._sess = FakeSess([429, 500, 200])
import time as _t
_t.sleep_orig = _t.sleep
mexc_api.time.sleep = lambda s: None
try:
    r = client._get_with_retry("https://x")
    check("GET thử lại tới khi 200", r.status_code == 200 and client._sess.calls == 3)
    client._sess = FakeSess([])
    out = client._signed("POST", "/order/create", {"a": 1})
    check("POST chạy đúng 1 lần (không thử lại)", client._sess.calls == 1 and out == {"ok": 1})
finally:
    mexc_api.time.sleep = _t.sleep_orig

# lệch đồng hồ với client giả
client2 = mexc_api.MexcClient()
client2.server_time_ms = lambda: int(_t.time() * 1000) - 3000
skew = client2.clock_skew_s()
check("lệch đồng hồ ~+3 giây", 2.0 < skew < 4.5)

# health payload
import dashboard
from config import Config
dashboard._ctx.update({"cfg": Config(), "executor": None, "scanner": None})
h = dashboard._health()
check("health có version/mode/ts", h["version"] == "6.0" and "ts" in h and "candles_bytes" in h)
check("overview có nút dừng khẩn", "DỪNG AUTO NGAY" in dashboard.overview_page())

# cú pháp tương thích Python 3.9 (bài học SyntaxError f-string lồng nhau)
bad = []
base = os.path.dirname(os.path.abspath(__file__))
for f in sorted(glob.glob(os.path.join(base, "*.py"))):
    try:
        ast.parse(open(f, encoding="utf-8").read(), filename=f, feature_version=(3, 9))
    except SyntaxError as e:
        bad.append((os.path.basename(f), e.lineno, e.msg))
check("toàn bộ file parse được với cú pháp Python 3.9", bad == [])
if bad:
    print(bad)

# log xoay vòng tạo được
import main as M
with tempfile.TemporaryDirectory() as d:
    import logging.handlers
    log = M.setup_logging()
    check("logger có handler file", any(isinstance(h, logging.handlers.RotatingFileHandler) for h in log.handlers))

print(f"\n{'TẤT CẢ PASS' if not fails else 'FAIL: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
