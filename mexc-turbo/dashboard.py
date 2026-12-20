# -*- coding: utf-8 -*-
"""
Dashboard web local của MEXC TURBO — mở tại http://127.0.0.1:8765

Hai tab:
  • Báo cáo : thống kê lệnh đã đóng (win%, PF, PnL, R, MaxDD), đường vốn,
              hiệu quả theo chiến lược/cặp/regime, lịch sử lệnh, vị thế đang mở,
              regime thị trường hiện tại từng cặp.
  • Cài đặt : điền API key MEXC + Telegram và mọi thông số giao dịch ngay trên
              giao diện (lưu vào .env), có nút kiểm tra API. Khóa bí mật hiển thị
              dạng ẩn; để trống ô khóa = giữ nguyên khóa cũ.

Chỉ chạy trên máy của bạn (127.0.0.1) — không mở ra internet.
Chạy kèm tool: tự bật khi chạy `python main.py`. Chạy riêng: `python dashboard.py`.
Lưu ý: sau khi lưu cài đặt, khởi động lại tool để áp dụng (cấu hình đọc lúc khởi động).
"""
import html
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import journal

BASE = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE, ".env")
STRATEGIES = ["ema", "breakout", "pullback", "macd", "supertrend", "squeeze", "meanrev", "stoch"]
TIMEFRAMES = ["Min1", "Min5", "Min15", "Min30", "Min60", "Hour4", "Hour8", "Day1"]

_ctx = {"cfg": None, "executor": None, "scanner": None}


# ---------------------------------------------------------------- .env
def read_env():
    vals = {}
    try:
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    vals[k.strip()] = v.strip()
    except FileNotFoundError:
        pass
    return vals


def write_env(updates):
    """Ghi cập nhật vào .env, giữ nguyên các dòng khác. Giá trị rỗng cho khóa bí mật = giữ cũ."""
    secret_keys = {"MEXC_API_SECRET", "TG_BOT_TOKEN"}
    lines, seen = [], set()
    try:
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = []
    out = []
    for line in lines:
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in updates:
                seen.add(k)
                if k in secret_keys and not updates[k]:
                    out.append(line)
                else:
                    out.append(f"{k}={updates[k]}")
                continue
        out.append(line)
    for k, v in updates.items():
        if k not in seen and not (k in secret_keys and not v):
            out.append(f"{k}={v}")
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def _mask(s):
    return (s[:4] + "••••" + s[-4:]) if len(s) > 8 else ("••••" if s else "")


# ---------------------------------------------------------------- HTML
CSS = """
body{font-family:system-ui,Segoe UI,Arial;background:#0f1419;color:#e6edf3;margin:0}
header{background:#161b22;padding:14px 20px;display:flex;gap:16px;align-items:center}
header h1{font-size:18px;margin:0}
nav a{color:#8b949e;text-decoration:none;padding:6px 14px;border-radius:8px}
nav a.on{background:#1f6feb;color:#fff}
main{padding:20px;max-width:1100px;margin:auto}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.card{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:14px}
.card b{font-size:22px;display:block}
.card span{color:#8b949e;font-size:12px}
table{width:100%;border-collapse:collapse;background:#161b22;border-radius:10px;overflow:hidden;margin:14px 0}
th,td{padding:8px 10px;text-align:left;font-size:13px;border-bottom:1px solid #30363d}
th{color:#8b949e}
.pos{color:#3fb950}.neg{color:#f85149}
h2{font-size:15px;margin:22px 0 6px}
label{display:block;margin:12px 0 4px;color:#8b949e;font-size:13px}
input,select{width:100%;padding:9px;background:#0d1117;border:1px solid #30363d;border-radius:8px;color:#e6edf3;box-sizing:border-box}
.chk{display:inline-flex;gap:6px;align-items:center;margin:4px 14px 4px 0}
.chk input{width:auto}
button{background:#1f6feb;color:#fff;border:0;padding:11px 22px;border-radius:8px;cursor:pointer;font-size:14px}
button.alt{background:#30363d}
.note{background:#2d2208;border:1px solid #9e7b1e;padding:10px 14px;border-radius:8px;font-size:13px}
.ok{background:#0d2818;border-color:#238636}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:700px){.grid{grid-template-columns:1fr}}
"""


def _page(title, tab, body):
    return f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} — MEXC TURBO</title><style>{CSS}</style></head><body>
<header><h1>🚀 MEXC TURBO</h1><nav>
<a href="/" class="{'on' if tab=='report' else ''}">📊 Báo cáo</a>
<a href="/settings" class="{'on' if tab=='settings' else ''}">⚙️ Cài đặt</a>
</nav></header><main>{body}</main></body></html>"""


def _fmt(x):
    try:
        return f"{float(x):,.4g}"
    except Exception:
        return html.escape(str(x))


def report_page():
    rows = journal.load()
    st = journal.stats(rows)
    ex = _ctx["executor"]
    sc = _ctx["scanner"]
    cfg = _ctx["cfg"]
    mode = ex.mode.upper() if ex else (cfg.trade_mode.upper() if cfg else "?")
    cards = [
        ("Chế độ", mode), ("Lệnh đã đóng", st["n"]), ("Win rate", f"{st['win']}%"),
        ("Profit Factor", st["pf"]), ("PnL ròng (USDT)", st["net_pnl"]),
        ("R ròng", st["net_r"]), ("R trung bình/lệnh", st["avg_r"]),
        ("Max drawdown", f"{st['max_dd_pct']}%"),
    ]
    body = '<div class="cards">' + "".join(
        f'<div class="card"><b>{html.escape(str(v))}</b><span>{k}</span></div>' for k, v in cards) + "</div>"

    if st["equity_r"]:
        body += """<h2>Đường vốn (chuẩn hóa 100, rủi ro 1%/lệnh theo R)</h2>
<canvas id="eq" width="1060" height="220" style="width:100%;background:#161b22;border-radius:10px"></canvas>
<script>
const d=""" + json.dumps(st["equity_r"]) + """;
const cv=document.getElementById('eq'),x=cv.getContext('2d');
const mn=Math.min(...d,100),mx=Math.max(...d,100),W=cv.width,H=cv.height;
x.strokeStyle='#3fb950';x.lineWidth=2;x.beginPath();
d.forEach((v,i)=>{const px=i/(d.length-1||1)*W,py=H-((v-mn)/(mx-mn||1))*(H-20)-10;i?x.lineTo(px,py):x.moveTo(px,py)});
x.stroke();x.strokeStyle='#8b949e';x.setLineDash([4,4]);x.beginPath();
const y100=H-((100-mn)/(mx-mn||1))*(H-20)-10;x.moveTo(0,y100);x.lineTo(W,y100);x.stroke();
</script>"""

    def group_table(title, groups):
        if not groups:
            return ""
        h = f"<h2>{title}</h2><table><tr><th>Nhóm</th><th>Lệnh</th><th>Win%</th><th>Net R</th><th>PnL USDT</th></tr>"
        for k, g in groups.items():
            cls = "pos" if g["net_r"] >= 0 else "neg"
            h += (f"<tr><td>{html.escape(str(k))}</td><td>{g['n']}</td><td>{g['win']}%</td>"
                  f"<td class='{cls}'>{g['net_r']:+.2f}</td><td class='{cls}'>{g['net_pnl']:+.2f}</td></tr>")
        return h + "</table>"

    body += group_table("Hiệu quả theo chiến lược", st["by_strategy"])
    body += group_table("Hiệu quả theo cặp", st["by_symbol"])
    body += group_table("Hiệu quả theo regime thị trường", st["by_regime"])

    # vị thế đang mở + regime hiện tại (khi chạy kèm tool)
    if ex is not None:
        body += "<h2>Vị thế đang mở</h2>"
        if ex.paper_positions:
            body += "<table><tr><th>Cặp</th><th>Hướng</th><th>Giá vào</th><th>SL</th><th>TP</th><th>Chiến lược</th><th>Regime</th></tr>"
            for sym, p in ex.paper_positions.items():
                body += (f"<tr><td>{sym}</td><td>{p['dir'].upper()}</td><td>{_fmt(p['entry'])}</td>"
                         f"<td>{_fmt(p['sl'])}</td><td>{_fmt(p['tp'])}</td>"
                         f"<td>{html.escape(str(p.get('by','')))}</td><td>{html.escape(str(p.get('regime','')))}</td></tr>")
            body += "</table>"
        else:
            body += "<p>Không có vị thế nào đang mở.</p>"
    if sc is not None and cfg is not None:
        body += "<h2>Xu hướng thị trường hiện tại</h2><table><tr><th>Cặp</th><th>Regime</th><th>Chi tiết</th></tr>"
        for sym in cfg.watchlist:
            try:
                rows_r = sc.report(sym)
                rg = rows_r[0] if rows_r else None
                body += (f"<tr><td>{sym}</td><td>{html.escape(str(rg[2].split(' — ')[0])) if rg else '?'}</td>"
                         f"<td>{html.escape(str(rg[2])) if rg else 'không lấy được nến'}</td></tr>")
            except Exception as e:
                body += f"<tr><td>{sym}</td><td>?</td><td>{html.escape(str(e))}</td></tr>"
        body += "</table>"

    body += "<h2>Lịch sử lệnh (100 lệnh gần nhất)</h2>"
    if rows:
        body += ("<table><tr><th>Đóng lúc</th><th>Cặp</th><th>Hướng</th><th>Vào</th><th>Ra</th>"
                 "<th>Lý do</th><th>PnL</th><th>R</th><th>Chiến lược</th><th>Regime</th></tr>")
        for r in reversed(rows[-100:]):
            cls = "pos" if r["pnl"] >= 0 else "neg"
            body += (f"<tr><td>{html.escape(str(r['ts_close']))}</td><td>{r['symbol']}</td>"
                     f"<td>{r['dir'].upper()}</td><td>{_fmt(r['entry'])}</td><td>{_fmt(r['exit'])}</td>"
                     f"<td>{html.escape(str(r['reason']))}</td><td class='{cls}'>{r['pnl']:+.2f}</td>"
                     f"<td class='{cls}'>{r['r']:+.2f}</td><td>{html.escape(str(r.get('by','')))}</td>"
                     f"<td>{html.escape(str(r.get('regime','')))}</td></tr>")
        body += "</table>"
    else:
        body += "<p>Chưa có lệnh nào đóng. Chạy tool ở chế độ paper, lệnh đóng sẽ tự ghi vào đây.</p>"
    return _page("Báo cáo", "report", body)


def settings_page(msg=""):
    e = read_env()

    def val(k, d=""):
        return html.escape(e.get(k, d))

    strat_on = set(x.strip() for x in e.get("STRATEGIES", "pullback,meanrev,supertrend,ema").split(","))
    checks = "".join(
        f'<label class="chk"><input type="checkbox" name="STRATEGIES" value="{s}"'
        f'{" checked" if s in strat_on else ""}> {s}</label>' for s in STRATEGIES)
    tf_opts = "".join(
        f'<option{" selected" if e.get("TIMEFRAME","Min15")==t else ""}>{t}</option>' for t in TIMEFRAMES)
    body = ""
    if msg:
        body += f'<div class="note ok">{html.escape(msg)}</div>'
    body += f"""
<div class="note">Trang này chỉ chạy trên máy của bạn (127.0.0.1). Khóa bí mật lưu vào file
<code>.env</code> trên máy bạn, không gửi đi đâu. Ô khóa để trống = giữ nguyên khóa cũ.
Sau khi lưu, <b>khởi động lại tool</b> để áp dụng.</div>
<form method="post" action="/settings">
<h2>🔑 API MEXC</h2>
<label>API Key (Access Key)</label>
<input name="MEXC_API_KEY" value="{val('MEXC_API_KEY')}" autocomplete="off">
<label>API Secret (Secret Key) — hiện tại: {_mask(e.get('MEXC_API_SECRET','')) or 'chưa có'}</label>
<input name="MEXC_API_SECRET" type="password" placeholder="Để trống nếu không đổi" autocomplete="off">
<p><button type="button" class="alt" onclick="testApi()">Kiểm tra API</button>
<span id="apiResult"></span></p>
<h2>📱 Telegram</h2>
<label>Bot Token — hiện tại: {_mask(e.get('TG_BOT_TOKEN','')) or 'chưa có'}</label>
<input name="TG_BOT_TOKEN" type="password" placeholder="Để trống nếu không đổi" autocomplete="off">
<label>Chat ID</label>
<input name="TG_CHAT_ID" value="{val('TG_CHAT_ID')}">
<h2>⚙️ Giao dịch</h2>
<div class="grid">
<div><label>Chế độ</label><select name="TRADE_MODE">
<option value="paper"{" selected" if e.get('TRADE_MODE','paper')=='paper' else ''}>paper (mô phỏng)</option>
<option value="live"{" selected" if e.get('TRADE_MODE')=='live' else ''}>live (lệnh thật ⚠️)</option></select></div>
<div><label>Tự động vào lệnh (AUTO)</label><select name="AUTO_TRADE">
<option value="true"{" selected" if e.get('AUTO_TRADE','true')=='true' else ''}>Bật</option>
<option value="false"{" selected" if e.get('AUTO_TRADE')=='false' else ''}>Tắt (chỉ báo tín hiệu)</option></select></div>
<div><label>Khung thời gian</label><select name="TIMEFRAME">{tf_opts}</select></div>
<div><label>Watchlist (cách nhau dấu phẩy)</label><input name="WATCHLIST" value="{val('WATCHLIST','BTC_USDT,ETH_USDT,SOL_USDT')}"></div>
<div><label>Rủi ro mỗi lệnh % (khuyên 0.5–1)</label><input name="RISK_PCT" value="{val('RISK_PCT','1.0')}"></div>
<div><label>Tối đa lệnh đồng thời</label><input name="MAX_CONCURRENT" value="{val('MAX_CONCURRENT','3')}"></div>
<div><label>Lỗ ngày tối đa % (dừng giao dịch)</label><input name="DAILY_MAX_LOSS_PCT" value="{val('DAILY_MAX_LOSS_PCT','5')}"></div>
<div><label>Cooldown mỗi cặp (phút)</label><input name="COOLDOWN_MIN" value="{val('COOLDOWN_MIN','15')}"></div>
<div><label>Đòn bẩy</label><input name="LEVERAGE" value="{val('LEVERAGE','5')}"></div>
<div><label>Chế độ margin</label><select name="MARGIN_MODE">
<option value="isolated"{" selected" if e.get('MARGIN_MODE','isolated')=='isolated' else ''}>isolated (cách ly)</option>
<option value="cross"{" selected" if e.get('MARGIN_MODE')=='cross' else ''}>cross</option></select></div>
<div><label>SL theo ATR ×</label><input name="SL_ATR" value="{val('SL_ATR','1.5')}"></div>
<div><label>TP theo ATR ×</label><input name="TP_ATR" value="{val('TP_ATR','2.4')}"></div>
<div><label>RR tối thiểu</label><input name="MIN_RR" value="{val('MIN_RR','1.3')}"></div>
<div><label>Số dư paper (USDT)</label><input name="PAPER_BALANCE" value="{val('PAPER_BALANCE','1000')}"></div>
</div>
<h2>🧠 Chiến lược</h2>
{checks}
<div class="grid">
<div><label>Số chiến lược đồng thuận tối thiểu</label><input name="MIN_AGREE" value="{val('MIN_AGREE','2')}"></div>
<div><label>Điểm 1 chiến lược để vào lệnh ngay</label><input name="SINGLE_STRONG" value="{val('SINGLE_STRONG','82')}"></div>
</div>
<p style="margin-top:20px"><button type="submit">💾 Lưu cài đặt</button></p>
</form>
<script>
async function testApi(){{
  const el=document.getElementById('apiResult'); el.textContent=' đang kiểm tra...';
  const r=await fetch('/api/test-api',{{method:'POST'}}); const d=await r.json();
  el.textContent=' '+(d.ok?('✅ API OK — equity '+d.equity+' USDT'):('❌ '+d.error));
}}
</script>"""
    return _page("Cài đặt", "settings", body)


# ---------------------------------------------------------------- server
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype="text/html; charset=utf-8", code=200):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        try:
            p = urlparse(self.path).path
            if p == "/settings":
                self._send(settings_page())
            elif p == "/api/stats":
                self._send(json.dumps(journal.stats(journal.load()), ensure_ascii=False),
                           "application/json; charset=utf-8")
            else:
                self._send(report_page())
        except Exception as e:  # noqa: BLE001 — không bao giờ trả trang trống
            import traceback
            traceback.print_exc()
            self._send(_page("Lỗi", "report",
                             f'<div class="note">Dashboard gặp lỗi: {html.escape(str(e))}<br>'
                             "Xem cửa sổ console của tool để biết chi tiết, hoặc báo lỗi này.</div>"),
                       code=500)

    def do_POST(self):
        p = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        if p == "/api/test-api":
            e = read_env()
            try:
                from mexc_api import MexcClient
                c = MexcClient(e.get("MEXC_API_KEY", ""), e.get("MEXC_API_SECRET", ""))
                b = c.balance_usdt()
                self._send(json.dumps({"ok": True, "equity": round(b["equity"], 2)}),
                           "application/json; charset=utf-8")
            except Exception as ex:  # noqa: BLE001
                self._send(json.dumps({"ok": False, "error": str(ex)[:200]}),
                           "application/json; charset=utf-8")
            return
        if p == "/settings":
            form = parse_qs(raw)
            updates = {}
            for k, v in form.items():
                if k == "STRATEGIES":
                    updates[k] = ",".join(v)
                else:
                    updates[k] = v[0].strip()
            if not updates.get("STRATEGIES"):
                updates["STRATEGIES"] = "pullback"
            write_env(updates)
            self._send(settings_page("Đã lưu vào .env ✅ — khởi động lại tool (python main.py) để áp dụng."))
            return
        self._send("404", code=404)


def start(cfg=None, executor=None, scanner=None, port=None, open_browser=False):
    _ctx.update({"cfg": cfg, "executor": executor, "scanner": scanner})
    port = port or int(os.environ.get("DASHBOARD_PORT", "8765"))
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{port}"
    print(f"📊 Dashboard: {url}  (tab Báo cáo + Cài đặt API)")
    if open_browser:
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:
            pass
    return srv


if __name__ == "__main__":
    start(open_browser=True)
    print("Nhấn Ctrl+C để thoát.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
