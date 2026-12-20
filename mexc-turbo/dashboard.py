# -*- coding: utf-8 -*-
"""
Dashboard web local của MEXC TURBO v3 — http://127.0.0.1:8765

Bốn màn hình:
  • Tổng quan  : thẻ thống kê, đường vốn, vị thế đang mở, regime live từng cặp
                 (tự làm mới mỗi 20 giây).
  • Chiến lược : bảng xếp hạng 100 chiến lược theo backtest (backtest_results.json)
                 + hiệu quả thật từ nhật ký lệnh, thư viện chiến lược theo họ.
  • Báo cáo    : lịch sử lệnh chi tiết, hiệu quả theo chiến lược/cặp/regime.
  • Cài đặt    : điền API MEXC + Telegram và mọi thông số (lưu vào .env),
                 nút kiểm tra API, chọn chiến lược theo họ.

Chỉ chạy trên máy của bạn (127.0.0.1). Chạy kèm tool: tự bật khi `python main.py`.
Chạy riêng: `python dashboard.py`. Lưu cài đặt xong cần khởi động lại tool.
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
RESULTS_PATH = os.path.join(BASE, "backtest_results.json")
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
    secret_keys = {"MEXC_API_SECRET", "TG_BOT_TOKEN"}
    try:
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = []
    out, seen = [], set()
    for line in lines:
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in updates:
                seen.add(k)
                out.append(line if (k in secret_keys and not updates[k]) else f"{k}={updates[k]}")
                continue
        out.append(line)
    for k, v in updates.items():
        if k not in seen and not (k in secret_keys and not v):
            out.append(f"{k}={v}")
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def _mask(s):
    return (s[:4] + "••••" + s[-4:]) if len(s) > 8 else ("••••" if s else "")


def _fmt(x, dec=4):
    try:
        return f"{float(x):,.{dec}g}"
    except Exception:
        return html.escape(str(x))


def load_backtest():
    try:
        with open(RESULTS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ---------------------------------------------------------------- giao diện
CSS = """
:root{--bg:#0a0e14;--panel:#111722;--panel2:#161e2d;--line:#22304a;--txt:#e8eef7;--mut:#8fa3bf;
--acc:#4f8cff;--acc2:#7c5cff;--grn:#2ecc8f;--red:#ff5d6c;--yel:#ffb84d}
*{box-sizing:border-box}body{font-family:Inter,system-ui,'Segoe UI',Arial;background:radial-gradient(1200px 600px at 80% -10%,#1b2a4a 0,var(--bg) 55%);color:var(--txt);margin:0;min-height:100vh}
.layout{display:flex;min-height:100vh}
aside{width:230px;background:rgba(17,23,34,.92);border-right:1px solid var(--line);padding:22px 16px;position:sticky;top:0;height:100vh}
.logo{font-size:20px;font-weight:800;background:linear-gradient(90deg,var(--acc),var(--acc2));-webkit-background-clip:text;background-clip:text;color:transparent}
.logo small{display:block;font-size:11px;color:var(--mut);-webkit-text-fill-color:var(--mut);font-weight:500;margin-top:2px}
nav{margin-top:26px;display:flex;flex-direction:column;gap:6px}
nav a{color:var(--mut);text-decoration:none;padding:11px 14px;border-radius:10px;font-size:14px}
nav a:hover{background:var(--panel2);color:var(--txt)}
nav a.on{background:linear-gradient(90deg,rgba(79,140,255,.22),rgba(124,92,255,.18));color:#fff;border:1px solid var(--line)}
main{flex:1;padding:26px 30px;max-width:1240px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:26px 0 10px}
.sub{color:var(--mut);font-size:13px;margin-bottom:18px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:14px}
.card{background:linear-gradient(160deg,var(--panel2),var(--panel));border:1px solid var(--line);border-radius:14px;padding:16px;box-shadow:0 8px 24px rgba(0,0,0,.25)}
.card b{font-size:24px;display:block}.card span{color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
.pos{color:var(--grn)}.neg{color:var(--red)}.warn{color:var(--yel)}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:hidden}
th,td{padding:9px 11px;text-align:left;font-size:13px;border-bottom:1px solid var(--line)}
th{color:var(--mut);font-weight:600;background:var(--panel2)}
tr:hover td{background:rgba(79,140,255,.05)}
.badge{display:inline-block;padding:2px 9px;border-radius:99px;font-size:11px;font-weight:700}
.b-up{background:rgba(46,204,143,.15);color:var(--grn)}.b-dn{background:rgba(255,93,108,.15);color:var(--red)}
.b-rg{background:rgba(255,184,77,.15);color:var(--yel)}.b-vl{background:rgba(255,93,108,.25);color:#ff8f9a}
.b-fam{background:rgba(124,92,255,.18);color:#b7a6ff}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px;margin:14px 0}
label{display:block;margin:12px 0 5px;color:var(--mut);font-size:13px}
input,select{width:100%;padding:10px 12px;background:#0b101b;border:1px solid var(--line);border-radius:10px;color:var(--txt)}
input:focus,select:focus{outline:2px solid var(--acc);border-color:transparent}
.chk{display:inline-flex;gap:6px;align-items:center;margin:4px 12px 4px 0;font-size:13px}
.chk input{width:auto}
button{background:linear-gradient(90deg,var(--acc),var(--acc2));color:#fff;border:0;padding:12px 24px;border-radius:10px;cursor:pointer;font-size:14px;font-weight:600}
button.alt{background:var(--panel2);border:1px solid var(--line)}
.note{background:rgba(255,184,77,.08);border:1px solid rgba(255,184,77,.4);padding:12px 16px;border-radius:10px;font-size:13px}
.ok{background:rgba(46,204,143,.08);border-color:rgba(46,204,143,.4)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:820px){.grid{grid-template-columns:1fr}aside{width:64px}aside .logo small,nav a span{display:none}main{padding:16px}}
canvas{width:100%;background:var(--panel);border:1px solid var(--line);border-radius:14px}
.live-dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--grn);margin-right:6px;animation:pulse 2s infinite}
@keyframes pulse{0%{opacity:1}50%{opacity:.3}100%{opacity:1}}
"""

JS_CHART = """
function drawEquity(id, data){
  const cv=document.getElementById(id); if(!cv||!data.length) return;
  const dpr=window.devicePixelRatio||1, W=cv.clientWidth, H=230;
  cv.width=W*dpr; cv.height=H*dpr;
  const x=cv.getContext('2d'); x.scale(dpr,dpr);
  const mn=Math.min(...data,100), mx=Math.max(...data,100), pad=12;
  const px=i=>pad+i/(data.length-1||1)*(W-2*pad), py=v=>H-pad-((v-mn)/(mx-mn||1))*(H-2*pad);
  const grad=x.createLinearGradient(0,0,0,H); grad.addColorStop(0,'rgba(79,140,255,.35)'); grad.addColorStop(1,'rgba(79,140,255,0)');
  x.beginPath(); data.forEach((v,i)=>i?x.lineTo(px(i),py(v)):x.moveTo(px(i),py(v)));
  x.lineTo(px(data.length-1),H-pad); x.lineTo(px(0),H-pad); x.closePath(); x.fillStyle=grad; x.fill();
  x.beginPath(); data.forEach((v,i)=>i?x.lineTo(px(i),py(v)):x.moveTo(px(i),py(v)));
  x.strokeStyle='#4f8cff'; x.lineWidth=2; x.stroke();
  x.strokeStyle='#8fa3bf'; x.setLineDash([4,4]); x.beginPath(); x.moveTo(pad,py(100)); x.lineTo(W-pad,py(100)); x.stroke();
}
"""


def _page(title, tab, body, extra_js=""):
    nav = [("overview", "/", "📊", "Tổng quan"), ("strategies", "/strategies", "🧠", "Chiến lược"),
           ("report", "/report", "📈", "Báo cáo"), ("settings", "/settings", "⚙️", "Cài đặt")]
    links = "".join(f'<a href="{u}" class="{"on" if tab == k else ""}">{ic} <span>{t}</span></a>'
                    for k, u, ic, t in nav)
    return f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} — MEXC TURBO v3</title><style>{CSS}</style></head><body>
<div class="layout"><aside><div class="logo">🚀 MEXC TURBO<small>v3 · 100 chiến lược × regime</small></div>
<nav>{links}</nav></aside><main>{body}</main></div>
<script>{JS_CHART}{extra_js}</script></body></html>"""


def _regime_badge(name):
    cls = {"TREND_UP": "b-up", "TREND_DOWN": "b-dn", "RANGE": "b-rg", "VOLATILE": "b-vl"}.get(name, "b-rg")
    return f'<span class="badge {cls}">{html.escape(str(name))}</span>'


def _stat_cards(st, mode):
    cards = [("Chế độ", mode), ("Lệnh đã đóng", st["n"]), ("Win rate", f"{st['win']}%"),
             ("Profit Factor", st["pf"]), ("PnL ròng (USDT)", st["net_pnl"]),
             ("R ròng", st["net_r"]), ("R trung bình", st["avg_r"]),
             ("Max drawdown", f"{st['max_dd_pct']}%")]
    return '<div class="cards">' + "".join(
        f'<div class="card"><b>{html.escape(str(v))}</b><span>{k}</span></div>' for k, v in cards) + "</div>"


def overview_page():
    rows = journal.load()
    st = journal.stats(rows)
    ex, cfg = _ctx["executor"], _ctx["cfg"]
    mode = ex.mode.upper() if ex else (cfg.trade_mode.upper() if cfg else "?")
    body = f'<h1>Tổng quan</h1><div class="sub"><span class="live-dot"></span>Dữ liệu trực tiếp · tự làm mới mỗi 20 giây</div>'
    body += _stat_cards(st, mode)
    body += '<h2>Đường vốn (chuẩn hóa 100 · rủi ro 1%/lệnh theo R)</h2><canvas id="eq"></canvas>'
    body += '<h2>🎯 Điểm vào lệnh đa khung (M1/M3/M5 + bias M15/M60/H4)</h2><div id="scores"><p class="sub">Đang tải…</p></div>'
    body += '<h2>Xu hướng thị trường hiện tại</h2><div id="regimes"><p class="sub">Đang tải…</p></div>'
    body += '<h2>Vị thế đang mở</h2><div id="positions"><p class="sub">Đang tải…</p></div>'
    body += ('<h2>⛔ Dừng khẩn cấp</h2><p class="sub">Tắt AUTO ngay lập tức (không tự đóng vị thế đang mở — '
             'SL/TP phía sàn vẫn bảo vệ). Bật lại bằng F5 hoặc /auto on.</p>'
             '<button onclick="emg()" style="background:#e5484d;color:#fff;border:0;padding:10px 18px;'
             'border-radius:8px;font-weight:700;cursor:pointer">DỪNG AUTO NGAY</button> '
             '<span id="emgmsg" class="sub"></span>'
             '<script>async function emg(){if(!confirm("Tắt AUTO ngay? Vị thế đang mở vẫn giữ nguyên với SL/TP."))return;'
             'const r=await fetch("/api/emergency-stop",{method:"POST"});const d=await r.json();'
             'document.getElementById("emgmsg").textContent=d.msg||"Đã tắt AUTO";}</script>')
    js = f"""
drawEquity('eq', {json.dumps(st['equity_r'])});
async function refresh(){{
  try{{
    const r=await fetch('/api/regimes'); const d=await r.json();
    let h='<table><tr><th>Cặp</th><th>Giá</th><th>Regime</th><th>RSI</th><th>Tín hiệu đang bắn</th></tr>';
    for(const s of d.symbols){{
      const sigs=s.signals.map(x=>x[0]+' '+x[1].toUpperCase()+' ('+Math.round(x[2])+')').join(', ')||'—';
      h+='<tr><td><b>'+s.symbol+'</b></td><td>'+s.price+'</td><td>'+s.badge+' <span class="sub">'+s.regime.diag+'</span></td><td>'+(s.rsi?Math.round(s.rsi):'—')+'</td><td>'+sigs+'</td></tr>';
    }}
    document.getElementById('regimes').innerHTML=h+'</table>';
    let sc='<table><tr><th>Cặp</th><th>Bias khung lớn</th><th>Điểm LONG</th><th>Điểm SHORT</th><th>Ngưỡng</th></tr>';
    for(const s of d.symbols){{
      const bar=v=>'<div style="background:#0b101b;border-radius:6px;overflow:hidden;min-width:110px"><div style="width:'+Math.min(100,v)+'%;height:14px;background:'+(v>=d.threshold?'linear-gradient(90deg,#2ecc8f,#4f8cff)':'#3a4a66')+'"></div></div><b>'+v+'</b>/100';
      sc+='<tr><td><b>'+s.symbol+'</b></td><td>'+(s.bias>0?'+':'')+s.bias+'</td><td>'+bar(s.score_long)+'</td><td>'+bar(s.score_short)+'</td><td>≥'+d.threshold+'</td></tr>';
    }}
    document.getElementById('scores').innerHTML=sc+'</table><p class="sub">Điểm = 55% chiến lược + 15% độ rộng họ + 20% bias khung lớn + 10% regime M5. Bấm F7 trên máy chạy tool để xem chi tiết.</p>';
    let p='<table><tr><th>Cặp</th><th>Hướng</th><th>Vào</th><th>SL</th><th>TP</th><th>Chiến lược</th></tr>';
    if(!d.positions.length) p='<p class="sub">Không có vị thế nào đang mở.</p>';
    else {{ for(const x of d.positions) p+='<tr><td>'+x.symbol+'</td><td>'+x.dir+'</td><td>'+x.entry+'</td><td>'+x.sl+'</td><td>'+x.tp+'</td><td>'+x.by+'</td></tr>'; p+='</table>'; }}
    document.getElementById('positions').innerHTML=p;
  }}catch(e){{}}
}}
refresh(); setInterval(refresh, 20000);
"""
    return _page("Tổng quan", "overview", body, js)


def strategies_page():
    bt = load_backtest()
    rows_j = journal.load()
    st = journal.stats(rows_j)
    body = '<h1>Chiến lược</h1><div class="sub">100 chiến lược · 12 họ · lọc theo regime · đồng thuận theo họ</div>'
    if bt:
        body += f'<div class="note ok">Backtest gần nhất: {html.escape(str(bt.get("generated","")))} · {", ".join(bt.get("symbols", []))} · đã trừ phí + trượt giá</div>'
        for run in bt.get("runs", []):
            body += f'<h2>Bảng xếp hạng — {run["tf"]} ({run["days"]} ngày)</h2>'
            body += '<table><tr><th>#</th><th>Chiến lược</th><th>Họ</th><th>Lệnh</th><th>Win%</th><th>PF (train)</th><th>Net R</th><th>PF (test)</th><th>Net R test</th></tr>'
            top = sorted(run["strategies"], key=lambda r: -r["train"]["pf"])[:20]
            for idx, r in enumerate(top, 1):
                tr, te = r["train"], r["test"]
                cls = "pos" if te["pf"] >= 1 else "neg"
                body += (f"<tr><td>{idx}</td><td><b>{r['name']}</b></td><td><span class='badge b-fam'>{r['family']}</span></td>"
                         f"<td>{tr['n']}</td><td>{tr['win']}%</td><td>{tr['pf']}</td><td>{tr['netR']:+.1f}</td>"
                         f"<td class='{cls}'>{te['pf']}</td><td class='{cls}'>{te['netR']:+.1f}</td></tr>")
            body += "</table>"
            body += f"<p class='sub'>Bộ ELITE (chọn theo train, kiểm chứng test): <b>{', '.join(run.get('elite', [])) or '—'}</b></p>"
            for label, c in run.get("combos", {}).items():
                f, te = c["full"], c["test"]
                body += (f"<p class='sub'>{label}: {f['n']} lệnh · PF {f['pf']} · Net R {f['netR']:+.1f} · "
                         f"MaxDD {f['dd']}% · test PF {te['pf']}</p>")
    else:
        body += '<div class="note">Chưa có kết quả backtest. Chạy <code>python backtest.py</code> để xếp hạng 100 chiến lược.</div>'
    if st["by_strategy"]:
        body += "<h2>Hiệu quả thật từ nhật ký lệnh</h2><table><tr><th>Chiến lược</th><th>Lệnh</th><th>Win%</th><th>Net R</th><th>PnL</th></tr>"
        for k, g in st["by_strategy"].items():
            cls = "pos" if g["net_r"] >= 0 else "neg"
            body += (f"<tr><td>{html.escape(str(k))}</td><td>{g['n']}</td><td>{g['win']}%</td>"
                     f"<td class='{cls}'>{g['net_r']:+.2f}</td><td class='{cls}'>{g['net_pnl']:+.2f}</td></tr>")
        body += "</table>"
    try:
        import strategies_lib as LIB
        cat = LIB.catalog()
        fams = {}
        for c in cat:
            fams.setdefault(c["family"], []).append(c)
        body += f"<h2>Thư viện {len(cat)} chiến lược</h2>"
        for fam, items in fams.items():
            body += f"<h2><span class='badge b-fam'>{fam}</span> · {len(items)} chiến lược</h2>"
            body += "<table><tr><th>Tên</th><th>Regime</th><th>Mô tả</th></tr>"
            for c in items:
                body += (f"<tr><td><b>{c['name']}</b></td><td>{', '.join(c['regimes'])}</td>"
                         f"<td>{html.escape(c['desc'])}</td></tr>")
            body += "</table>"
    except Exception as e:
        body += f"<p class='sub'>Không tải được thư viện: {html.escape(str(e))}</p>"
    return _page("Chiến lược", "strategies", body)


def _health():
    """Sức khỏe hệ thống cho /api/health (v6): heartbeat, feed, vị thế, sổ bóng, đĩa."""
    import time as _time
    cfg, ex, sc = _ctx.get("cfg"), _ctx.get("executor"), _ctx.get("scanner")
    hb = {}
    try:
        with open(os.path.join(BASE, "heartbeat.json"), encoding="utf-8") as f:
            hb = json.load(f)
    except Exception:
        pass
    now = _time.time()
    def _size(path):
        try:
            return os.path.getsize(path)
        except Exception:
            return 0
    candles_bytes = 0
    try:
        cd = os.path.join(BASE, "candles")
        if os.path.isdir(cd):
            candles_bytes = sum(_size(os.path.join(cd, x)) for x in os.listdir(cd))
    except Exception:
        pass
    sh_n = 0
    try:
        sh = getattr(sc, "shadow", None) if sc else None
        if sh is not None:
            sh_n = sh.stats()["overall"]["n"]
    except Exception:
        pass
    try:
        from config import VERSION
    except Exception:
        VERSION = "?"
    return {
        "version": VERSION,
        "ok": bool(hb) and (now - float(hb.get("ts", 0)) < 120),
        "heartbeat_age_s": round(now - float(hb.get("ts", now)), 1) if hb else None,
        "mode": getattr(ex, "mode", None) if ex else None,
        "auto": getattr(ex, "auto_on", None) if ex else None,
        "paused": hb.get("paused"),
        "n_open": hb.get("n_open"),
        "err_streak": hb.get("err_streak"),
        "shadow_closed": sh_n,
        "journal_bytes": _size(os.path.join(BASE, "trades.jsonl")),
        "candles_bytes": candles_bytes,
        "ts": now,
    }


def _shadow_section():
    """Sổ bóng (band slots) + tay ngược xu hướng bóng + trọng số họ tham khảo."""
    sc = _ctx.get("scanner")
    out = "<h2>👻 Sổ bóng — học ngưỡng điểm từ paper (không vào lệnh thật)</h2>"
    try:
        sh = getattr(sc, "shadow", None) if sc else None
        if sh is None:
            from shadow import ShadowBook
            sh = ShadowBook(cfg=_ctx.get("cfg"), slot_mode="band")
        st = sh.stats()
        vd = sh.verdict()
        aw = sh.adaptive_weights()

        def band_table(title, groups):
            h = f"<h3>{title}</h3><table><tr><th>Vùng điểm</th><th>Lệnh</th><th>Win%</th><th>PF</th><th>Net R</th><th>Avg R</th><th>MaxDD</th></tr>"
            for k, g in groups.items():
                cls = "pos" if g["net_r"] >= 0 else "neg"
                h += (f"<tr><td>{html.escape(str(k))}</td><td>{g['n']}</td><td>{g['win_pct']}%</td>"
                      f"<td>{g['pf']}</td><td class='{cls}'>{g['net_r']:+.2f}</td>"
                      f"<td class='{cls}'>{g['avg_r']:+.3f}</td><td>{g['max_dd_pct']}%</td></tr>")
            return h + "</table>"

        out += band_table("Theo vùng điểm — tập đủ cổng (so sánh chốt ngưỡng)", st["by_band_gated"])
        out += f"<div class='note'>{html.escape(str(vd.get('suggestion', '')))}</div>"
        # v5.1: A/B thoát lệnh trên cùng lệnh bóng
        ec = st.get("exit_compare_gated") or {}
        if ec:
            fx, pa = ec.get("fixed", {}), ec.get("partial15", {})
            out += "<h3>A/B thoát lệnh (cùng lệnh bóng, tập đủ cổng)</h3>"
            out += ("<table><tr><th>Kiểu thoát</th><th>Lệnh đã kích hoạt</th><th>Win%</th><th>PF</th><th>Net R</th><th>Avg R</th></tr>"
                    f"<tr><td>SL/TP cố định</td><td>{fx.get('n', 0)}</td><td>{fx.get('win_pct', 0)}%</td><td>{fx.get('pf', 0)}</td><td>{fx.get('net_r', 0):+.2f}</td><td>{fx.get('avg_r', 0):+.3f}</td></tr>"
                    f"<tr><td>Chốt 50% tại 1.5R + hòa vốn</td><td>{pa.get('n', 0)}</td><td>{pa.get('win_pct', 0)}%</td><td>{pa.get('pf', 0)}</td><td>{pa.get('net_r', 0):+.2f}</td><td>{pa.get('avg_r', 0):+.3f}</td></tr></table>")
            out += (f"<p class='sub'>Chênh kỳ vọng partial − cố định: {ec.get('delta_exp', 0):+.3f}R/lệnh "
                    f"(chỉ bật partial khi ≥ +0.02R qua ≥50 lệnh kích hoạt).</p>")
        out += (f"<p class='sub'>Lệnh bóng đang mở: {st['open_n']} · đang chờ khớp: {st['pending_n']} · "
                f"tổng lệnh bóng đã đóng: {st['overall']['n']} (PF {st['overall']['pf']}, net {st['overall']['net_r']:+.2f}R)</p>")
        # trọng số họ thích ứng (chỉ hiển thị)
        wh = "<h3>Trọng số họ thích ứng (tham khảo — chưa áp vào điểm thật)</h3><table><tr><th>Họ</th><th>w</th><th>Lệnh</th><th>Avg R</th></tr>"
        for fam, w in aw["weights"].items():
            wh += (f"<tr><td>{html.escape(fam)}</td><td>{w['w']}</td><td>{w['n']}</td>"
                   f"<td>{w['avg_r'] if w['avg_r'] is not None else '—'}</td></tr>")
        out += wh + "</table>"
    except Exception as e:  # noqa: BLE001
        out += f"<p class='sub'>Sổ bóng chưa sẵn sàng: {html.escape(str(e))}</p>"
    try:
        cs = getattr(sc, "counter_shadow", None) if sc else None
        if cs is None:
            from counter_shadow import CounterShadow
            cs = CounterShadow(cfg=_ctx.get("cfg"))
        cst = cs.stats()
        out += "<h3>↩️ Tay ngược xu hướng strict 3/3 (bóng riêng)</h3>"
        out += "<table><tr><th>Tập</th><th>Lệnh</th><th>Win%</th><th>PF</th><th>Net R</th><th>Avg R</th></tr>"
        for k, g in (("Tất cả (RR≥1.0)", cst["all"]), ("RR≥1.5", cst["rr15"]),
                     ("LONG", cst["long"]), ("SHORT", cst["short"])):
            cls = "pos" if g["net_r"] >= 0 else "neg"
            out += (f"<tr><td>{k}</td><td>{g['n']}</td><td>{g['win']}%</td><td>{g['pf']}</td>"
                    f"<td class='{cls}'>{g['net_r']:+.2f}</td><td class='{cls}'>{g['avg_r']:+.3f}</td></tr>")
        out += "</table>"
        n_all = cst["all"]["n"]
        pf_all = cst["all"]["pf"]
        if n_all < 30:
            verdict_c = f"Cần thêm {30 - n_all} lệnh bóng nữa mới xét thăng cấp/khai tử (tiêu chí: ≥30 lệnh, PF ≥1.3 thăng cấp, PF <0.8 khai tử)."
        elif isinstance(pf_all, (int, float)) and pf_all < 0.8:
            verdict_c = "KHAI TỬ: PF <0.8 sau ≥30 lệnh — tay ngược strict không có lợi thế, tắt COUNTER_SHADOW_ENABLED."
        elif isinstance(pf_all, (int, float)) and pf_all >= 1.3:
            verdict_c = "ỨNG VIÊN THĂNG CẤP: PF ≥1.3 sau ≥30 lệnh — xét đưa vào paper thật rủi ro nhỏ sau khi xem kỹ từng lệnh."
        else:
            verdict_c = "Tiếp tục ghi bóng: PF chưa chạm ngưỡng thăng cấp (1.3) hay khai tử (0.8)."
        out += f"<div class='note'>{html.escape(verdict_c)}</div>"
        out += f"<p class='sub'>Vị thế ngược bóng đang mở: {len(cst['open'])}.</p>"
    except Exception as e:  # noqa: BLE001
        out += f"<p class='sub'>Tay ngược bóng chưa sẵn sàng: {html.escape(str(e))}</p>"
    # v5.1: tay bóng Min60 elite-12 đối chứng
    try:
        es = getattr(sc, "elite_shadow", None) if sc else None
        if es is None:
            from elite_shadow import EliteShadow
            es = EliteShadow(cfg=_ctx.get("cfg"))
        est = es.stats()
        a = est["all"]
        out += "<h3>🏆 Tay bóng Min60 elite-12 (đối chứng hệ khung nhỏ)</h3>"
        out += ("<table><tr><th>Tập</th><th>Lệnh</th><th>Win%</th><th>PF</th><th>Net R</th><th>Avg R</th></tr>"
                f"<tr><td>Tất cả</td><td>{a['n']}</td><td>{a['win']}%</td><td>{a['pf']}</td><td>{a['net_r']:+.2f}</td><td>{a['avg_r']:+.3f}</td></tr>")
        for sym, g in est["by_symbol"].items():
            out += (f"<tr><td>{html.escape(sym)}</td><td>{g['n']}</td><td>{g['win']}%</td><td>{g['pf']}</td>"
                    f"<td>{g['net_r']:+.2f}</td><td>{g['avg_r']:+.3f}</td></tr>")
        out += "</table>"
        out += (f"<p class='sub'>Vị thế elite bóng đang mở: {len(est['open'])}. "
                f"Backtest lịch sử elite: PF 1.25/180 ngày. Sau 4–8 tuần, hệ nào PF cao hơn trên cùng giai đoạn thì hệ đó được xét tiền thật.</p>")
    except Exception as e:  # noqa: BLE001
        out += f"<p class='sub'>Tay bóng elite chưa sẵn sàng: {html.escape(str(e))}</p>"
    return out


def report_page():
    rows = journal.load()
    st = journal.stats(rows)
    body = '<h1>Báo cáo chi tiết</h1><div class="sub">Mọi lệnh đã đóng đều ghi vào nhật ký trên máy bạn</div>'
    body += _stat_cards(st, (_ctx["executor"].mode.upper() if _ctx["executor"] else "?"))
    body += '<h2>Đường vốn</h2><canvas id="eq"></canvas>'

    def group_table(title, groups):
        if not groups:
            return ""
        h = f"<h2>{title}</h2><table><tr><th>Nhóm</th><th>Lệnh</th><th>Win%</th><th>Net R</th><th>PnL USDT</th></tr>"
        for k, g in groups.items():
            cls = "pos" if g["net_r"] >= 0 else "neg"
            h += (f"<tr><td>{html.escape(str(k))}</td><td>{g['n']}</td><td>{g['win']}%</td>"
                  f"<td class='{cls}'>{g['net_r']:+.2f}</td><td class='{cls}'>{g['net_pnl']:+.2f}</td></tr>")
        return h + "</table>"

    body += group_table("Theo chiến lược", st["by_strategy"])
    body += group_table("Theo cặp", st["by_symbol"])
    body += group_table("Theo regime", st["by_regime"])
    body += group_table("Theo họ chiến lược (PF theo R)", st.get("by_family", {}))
    body += group_table("Theo vùng điểm vào lệnh", st.get("by_score_band", {}))
    body += group_table("Theo phiên (giờ UTC lúc vào lệnh)", st.get("by_session", {}))
    body += group_table("Theo giờ UTC", st.get("by_hour", {}))
    # v5.1: kết luận khóa giờ theo tiêu chí chốt trước (PF <0.8 qua ≥100 lệnh)
    _sess = st.get("by_session", {})
    _bad = [k for k, g in _sess.items()
            if g.get("n", 0) >= 100 and isinstance(g.get("pf"), (int, float)) and g["pf"] < 0.8]
    if _bad:
        body += (f"<div class='note'>Phiên {', '.join(html.escape(b) for b in _bad)} đạt tiêu chí khóa giờ "
                 f"(PF &lt;0.8 qua ≥100 lệnh) — cân nhắc đặt BLOCK_HOURS_UTC trong tab Cài đặt.</div>")
    else:
        _maxn = max([g.get("n", 0) for g in _sess.values()] or [0])
        body += (f"<p class='sub'>Khóa giờ: chưa phiên nào đủ tiêu chí (cần ≥100 lệnh/phiên và PF &lt;0.8; "
                 f"phiên nhiều lệnh nhất hiện có {_maxn} lệnh).</p>")
    body += _shadow_section()
    body += "<h2>Lịch sử lệnh (100 gần nhất)</h2>"
    if rows:
        body += ("<table><tr><th>Đóng lúc</th><th>Cặp</th><th>Hướng</th><th>Vào</th><th>Ra</th>"
                 "<th>Lý do</th><th>PnL</th><th>R</th><th>Chiến lược</th><th>Regime</th></tr>")
        for r in reversed(rows[-100:]):
            cls = "pos" if r["pnl"] >= 0 else "neg"
            body += (f"<tr><td>{html.escape(str(r['ts_close']))}</td><td>{r['symbol']}</td>"
                     f"<td>{r['dir'].upper()}</td><td>{_fmt(r['entry'])}</td><td>{_fmt(r['exit'])}</td>"
                     f"<td>{html.escape(str(r['reason']))}</td><td class='{cls}'>{r['pnl']:+.2f}</td>"
                     f"<td class='{cls}'>{r['r']:+.2f}</td><td>{html.escape(str(r.get('by','')))}</td>"
                     f"<td>{_regime_badge(r.get('regime',''))}</td></tr>")
        body += "</table>"
    else:
        body += "<p class='sub'>Chưa có lệnh nào đóng. Chạy paper, lệnh đóng sẽ tự xuất hiện tại đây.</p>"
    return _page("Báo cáo", "report", body, f"drawEquity('eq', {json.dumps(st['equity_r'])});")


def settings_page(msg=""):
    e = read_env()

    def val(k, d=""):
        return html.escape(e.get(k, d))

    try:
        import strategies_lib as LIB
        cat = LIB.catalog()
    except Exception:
        cat = []
    cur = e.get("STRATEGIES", "all").lower()
    use_all = cur == "all" or "all" in [x.strip() for x in cur.split(",")]
    on = set()
    if not use_all:
        for x in cur.split(","):
            on.add(LIB.resolve(x.strip()) if cat else x.strip())
    fams = {}
    for c in cat:
        fams.setdefault(c["family"], []).append(c)
    fam_html = ""
    for fam, items in fams.items():
        fam_html += f"<p style='margin:14px 0 4px'><span class='badge b-fam'>{fam}</span></p>"
        for c in items:
            checked = " checked" if (use_all or c["name"] in on) else ""
            fam_html += (f'<label class="chk"><input type="checkbox" name="STRATEGIES" value="{c["name"]}"{checked}>'
                         f' {c["name"]}</label>')
    tf_opts = "".join(
        f'<option{" selected" if e.get("TIMEFRAME","Min15")==t else ""}>{t}</option>' for t in TIMEFRAMES)
    body = '<h1>Cài đặt</h1><div class="sub">Điền API và thông số ngay tại đây — lưu vào .env trên máy bạn</div>'
    if msg:
        body += f'<div class="note ok">{html.escape(msg)}</div>'
    body += f"""
<div class="note">Trang này chỉ chạy trên máy của bạn (127.0.0.1). Ô khóa để trống = giữ nguyên khóa cũ.
Sau khi lưu, <b>khởi động lại tool</b> để áp dụng.</div>
<form method="post" action="/settings">
<div class="panel"><h2 style="margin-top:0">🔑 API MEXC</h2>
<label>API Key (Access Key)</label>
<input name="MEXC_API_KEY" value="{val('MEXC_API_KEY')}" autocomplete="off">
<label>API Secret — hiện tại: {_mask(e.get('MEXC_API_SECRET','')) or 'chưa có'}</label>
<input name="MEXC_API_SECRET" type="password" placeholder="Để trống nếu không đổi" autocomplete="off">
<p><button type="button" class="alt" onclick="testApi()">Kiểm tra API</button> <span id="apiResult"></span></p>
<label>Telegram Bot Token — hiện tại: {_mask(e.get('TG_BOT_TOKEN','')) or 'chưa có'}</label>
<input name="TG_BOT_TOKEN" type="password" placeholder="Để trống nếu không đổi" autocomplete="off">
<label>Telegram Chat ID</label>
<input name="TG_CHAT_ID" value="{val('TG_CHAT_ID')}">
</div>
<div class="panel"><h2 style="margin-top:0">⚙️ Giao dịch & rủi ro</h2>
<div class="grid">
<div><label>Chế độ</label><select name="TRADE_MODE">
<option value="paper"{" selected" if e.get('TRADE_MODE','paper')=='paper' else ''}>paper (mô phỏng)</option>
<option value="live"{" selected" if e.get('TRADE_MODE')=='live' else ''}>live (lệnh thật ⚠️)</option></select></div>
<div><label>Tự động vào lệnh (AUTO)</label><select name="AUTO_TRADE">
<option value="true"{" selected" if e.get('AUTO_TRADE','true')=='true' else ''}>Bật</option>
<option value="false"{" selected" if e.get('AUTO_TRADE')=='false' else ''}>Tắt (chỉ báo tín hiệu)</option></select></div>
<div><label>Khung thời gian</label><select name="TIMEFRAME">{tf_opts}</select></div>
<div><label>Watchlist (cách nhau dấu phẩy)</label><input name="WATCHLIST" value="{val('WATCHLIST','BTC_USDT,ETH_USDT,SOL_USDT')}"></div>
<div><label>Rủi ro mỗi lệnh % (khuyên 0.5)</label><input name="RISK_PCT" value="{val('RISK_PCT','0.5')}"></div>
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
<div><label>Số HỌ đồng thuận tối thiểu</label><input name="MIN_AGREE" value="{val('MIN_AGREE','2')}"></div>
<div><label>Điểm 1 họ để vào lệnh ngay</label><input name="SINGLE_STRONG" value="{val('SINGLE_STRONG','82')}"></div>
<div><label>Đa khung M1/M3/M5 + bias (v4)</label><select name="MTF_MODE">
<option value="true"{" selected" if e.get('MTF_MODE','true')=='true' else ''}>Bật — đánh M1/M3/M5, khung lớn bổ trợ</option>
<option value="false"{" selected" if e.get('MTF_MODE')=='false' else ''}>Tắt — đơn khung theo TIMEFRAME</option></select></div>
<div><label>Ngưỡng điểm vào lệnh (0–100)</label><input name="SCORE_THRESHOLD" value="{val('SCORE_THRESHOLD','70')}"></div>
<div><label>SL tối thiểu (bps của giá, chống phí)</label><input name="MIN_SL_BPS" value="{val('MIN_SL_BPS','15')}"></div>
<div><label>Xác nhận khung lớn khi vào lệnh</label><select name="HTF_CONFIRM">
<option value="m60"{" selected" if e.get('HTF_CONFIRM','m60')=='m60' else ''}>M60 không ngược xu hướng (khuyến nghị)</option>
<option value="bias"{" selected" if e.get('HTF_CONFIRM')=='bias' else ''}>Bias khung lớn không ngược chiều</option>
<option value="family"{" selected" if e.get('HTF_CONFIRM')=='family' else ''}>Cần họ chiến lược M15/M60 đồng hướng</option>
<option value="off"{" selected" if e.get('HTF_CONFIRM')=='off' else ''}>Tắt (chỉ chặn bias chống mạnh)</option></select></div>
<div><label>Phím xem điểm</label><input name="HK_SCORE" value="{val('HK_SCORE','F7')}"></div>
<div><label>Phím tạm dừng quét</label><input name="HK_PAUSE" value="{val('HK_PAUSE','F8')}"></div>
<div><label>Sổ bóng học ngưỡng (v5)</label><select name="SHADOW_ENABLED">
<option value="true"{" selected" if e.get('SHADOW_ENABLED','true')=='true' else ''}>Bật — ghi lệnh ảo theo vùng điểm</option>
<option value="false"{" selected" if e.get('SHADOW_ENABLED')=='false' else ''}>Tắt</option></select></div>
<div><label>Tay ngược xu hướng bóng strict</label><select name="COUNTER_SHADOW_ENABLED">
<option value="true"{" selected" if e.get('COUNTER_SHADOW_ENABLED','true')=='true' else ''}>Bật (chỉ ghi bóng)</option>
<option value="false"{" selected" if e.get('COUNTER_SHADOW_ENABLED')=='false' else ''}>Tắt</option></select></div>
<div><label>Tay bóng Min60 elite-12 (đối chứng)</label><select name="ELITE_SHADOW_ENABLED">
<option value="true"{" selected" if e.get('ELITE_SHADOW_ENABLED','true')=='true' else ''}>Bật (chỉ ghi bóng)</option>
<option value="false"{" selected" if e.get('ELITE_SHADOW_ENABLED')=='false' else ''}>Tắt</option></select></div>
<div><label>Ghi nến M1 vĩnh viễn (xây dữ liệu dài hạn)</label><select name="CANDLE_RECORD">
<option value="true"{" selected" if e.get('CANDLE_RECORD','true')=='true' else ''}>Bật — lưu candles/ trên máy</option>
<option value="false"{" selected" if e.get('CANDLE_RECORD')=='false' else ''}>Tắt</option></select></div>
<div><label>Funding guard (chặn lệnh ngược funding cực đoan)</label><select name="FUNDING_GUARD">
<option value="warn"{" selected" if e.get('FUNDING_GUARD')=='warn' else ''}>warn — chỉ ghi nhận</option>
<option value="block"{" selected" if e.get('FUNDING_GUARD','block')=='block' else ''}>block — chặn khi |funding|≥0.05% và ≤30′ tới kỳ</option>
<option value="off"{" selected" if e.get('FUNDING_GUARD')=='off' else ''}>Tắt</option></select></div>
<div><label>Trailing / hòa vốn (chỉ bật khi backtest v5 thắng)</label><select name="TRAIL_MODE">
<option value="off"{" selected" if e.get('TRAIL_MODE','off')=='off' else ''}>off — SL/TP cố định</option>
<option value="be"{" selected" if e.get('TRAIL_MODE')=='be' else ''}>be — dời SL về hòa vốn khi +1R</option>
<option value="atr"{" selected" if e.get('TRAIL_MODE')=='atr' else ''}>atr — trailing ATR sau +1.5R</option>
<option value="partial"{" selected" if e.get('TRAIL_MODE')=='partial' else ''}>partial — chốt 50% tại +1R + hòa vốn</option></select></div>
<div><label>Trần rủi ro cùng hướng % (danh mục)</label><input name="MAX_PORTFOLIO_RISK_PCT" value="{val('MAX_PORTFOLIO_RISK_PCT','2.5')}"></div>
<div><label>Trần notional mỗi lệnh (× vốn)</label><input name="MAX_NOTIONAL_X" value="{val('MAX_NOTIONAL_X','4')}"></div>
<div><label>Hệ số vol (size theo biến động M60)</label><select name="VOL_FACTOR_ENABLED">
<option value="true"{" selected" if e.get('VOL_FACTOR_ENABLED','true')=='true' else ''}>Bật (kẹp 0.5–1.25)</option>
<option value="false"{" selected" if e.get('VOL_FACTOR_ENABLED')=='false' else ''}>Tắt</option></select></div>
<div><label>Giờ UTC cấm vào lệnh (vd 0,1,2 — trống = không cấm)</label><input name="BLOCK_HOURS_UTC" value="{val('BLOCK_HOURS_UTC','')}"></div>
<div><label>Watchdog: cảnh báo khi mất feed (phút)</label><input name="WATCHDOG_ALERT_MIN" value="{val('WATCHDOG_ALERT_MIN','5')}"></div>
<div><label>Token dashboard (trống = không khóa; đặt khi mở dashboard ra mạng LAN)</label><input name="DASHBOARD_TOKEN" value="{val('DASHBOARD_TOKEN','')}"></div>
</div></div>
<div class="panel"><h2 style="margin-top:0">🧠 Chiến lược (100 chiến lược · 12 họ)</h2>
<p class="sub">Tick chọn chiến lược muốn bật. Đồng thuận tính theo HỌ nên bật nhiều biến thể cùng họ không gây trùng lặp.</p>
{fam_html}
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

    def _json(self, obj, code=200):
        self._send(json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8", code=code)

    def do_GET(self):
        try:
            p = urlparse(self.path).path
            if p == "/settings":
                self._send(settings_page())
            elif p == "/strategies":
                self._send(strategies_page())
            elif p == "/report":
                self._send(report_page())
            elif p == "/api/health":
                self._json(_health())
            elif p == "/api/stats":
                self._json(journal.stats(journal.load()))
            elif p == "/api/shadow":
                sc = _ctx.get("scanner")
                sh = getattr(sc, "shadow", None) if sc else None
                if sh is None:
                    from shadow import ShadowBook
                    sh = ShadowBook(cfg=_ctx.get("cfg"), slot_mode="band")
                cs = getattr(sc, "counter_shadow", None) if sc else None
                if cs is None:
                    from counter_shadow import CounterShadow
                    cs = CounterShadow(cfg=_ctx.get("cfg"))
                es = getattr(sc, "elite_shadow", None) if sc else None
                if es is None:
                    from elite_shadow import EliteShadow
                    es = EliteShadow(cfg=_ctx.get("cfg"))
                self._json({"shadow": sh.stats(), "verdict": sh.verdict(),
                            "weights": sh.adaptive_weights(), "counter": cs.stats(),
                            "elite": es.stats()})
            elif p == "/api/regimes":
                self._json(self._regimes())
            else:
                self._send(overview_page())
        except Exception as e:  # noqa: BLE001 — không bao giờ trả trang trống
            import traceback
            traceback.print_exc()
            self._send(_page("Lỗi", "overview",
                             f'<div class="note">Dashboard gặp lỗi: {html.escape(str(e))}<br>'
                             "Xem cửa sổ console của tool để biết chi tiết.</div>"), code=500)

    def _regimes(self):
        sc, cfg, ex = _ctx["scanner"], _ctx["cfg"], _ctx["executor"]
        symbols = []
        if sc is not None and cfg is not None:
            for sym in cfg.watchlist:
                try:
                    r = sc.regime_of(sym)
                    if r:
                        entry = {
                            "symbol": sym, "price": _fmt(r["price"]),
                            "rsi": r["rsi"], "regime": r["regime"],
                            "badge": _regime_badge(r["regime"]["name"]),
                            "signals": [[n, d, s] for n, d, s in r["signals"]],
                            "bias": 0, "score_long": 0, "score_short": 0,
                        }
                        if getattr(cfg, "mtf_mode", False) and hasattr(sc, "score_of"):
                            info = sc.score_of(sym)
                            if info:
                                entry["bias"] = info["bias"]
                                entry["score_long"] = info["scored"].get("long", {}).get("score", 0)
                                entry["score_short"] = info["scored"].get("short", {}).get("score", 0)
                                entry["regime"] = info["exec_regimes"]["Min5"]
                                entry["badge"] = _regime_badge(info["exec_regimes"]["Min5"]["name"])
                                entry["vol_factor"] = info.get("vol_factor", 1.0)
                        try:
                            fr, fm = sc.funding_of(sym)
                            entry["funding_pct"] = (round(fr * 100, 4) if fr is not None else None)
                            entry["funding_in_min"] = (round(fm) if fm is not None else None)
                        except Exception:
                            entry["funding_pct"] = None
                        symbols.append(entry)
                except Exception:
                    continue
        positions = []
        if ex is not None and getattr(ex, "paper_positions", None):
            for sym, p in ex.paper_positions.items():
                positions.append({"symbol": sym, "dir": p["dir"].upper(),
                                  "entry": _fmt(p["entry"]), "sl": _fmt(p["sl"]),
                                  "tp": _fmt(p["tp"]), "by": html.escape(str(p.get("by", "")))})
        return {"symbols": symbols, "positions": positions,
                "threshold": getattr(cfg, "score_threshold", 70) if cfg else 70}

    def _token_ok(self):
        cfg = _ctx.get("cfg")
        tok = getattr(cfg, "dashboard_token", "") if cfg else ""
        if not tok:
            return True
        q = parse_qs(urlparse(self.path).query)
        given = self.headers.get("X-Dashboard-Token") or (q.get("token", [""])[0])
        return given == tok

    def do_POST(self):
        try:
            p = urlparse(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length).decode("utf-8") if length else ""
            if p == "/api/emergency-stop":
                if not self._token_ok():
                    self._json({"ok": False, "msg": "Thiếu token dashboard"}, code=403)
                    return
                ex = _ctx.get("executor")
                if ex is None:
                    self._json({"ok": False, "msg": "Executor chưa sẵn sàng"}, code=503)
                    return
                ex.set_auto(False)
                try:
                    ex.notify("⛔ DỪNG KHẨN CẤP từ dashboard: AUTO đã TẮT. Vị thế đang mở giữ nguyên SL/TP phía sàn.")
                except Exception:
                    pass
                self._json({"ok": True, "msg": "AUTO đã TẮT. Bật lại bằng F5 hoặc /auto on."})
                return
            if p in ("/settings", "/api/test-api") and not self._token_ok():
                self._send("Thiếu token dashboard", code=403)
                return
            if p == "/api/test-api":
                e = read_env()
                try:
                    from mexc_api import MexcClient
                    c = MexcClient(e.get("MEXC_API_KEY", ""), e.get("MEXC_API_SECRET", ""))
                    b = c.balance_usdt()
                    self._json({"ok": True, "equity": round(b["equity"], 2)})
                except Exception as ex:  # noqa: BLE001
                    self._json({"ok": False, "error": str(ex)[:200]})
                return
            if p == "/settings":
                form = parse_qs(raw)
                updates = {}
                for k, v in form.items():
                    updates[k] = ",".join(v) if k == "STRATEGIES" else v[0].strip()
                try:
                    import strategies_lib as LIB
                    if len(form.get("STRATEGIES", [])) >= len(LIB.REGISTRY):
                        updates["STRATEGIES"] = "all"
                except Exception:
                    pass
                if not updates.get("STRATEGIES"):
                    updates["STRATEGIES"] = "all"
                write_env(updates)
                self._send(settings_page("Đã lưu vào .env ✅ — khởi động lại tool (python main.py) để áp dụng."))
                return
            self._send("404", code=404)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            self._send(_page("Lỗi", "settings",
                             f'<div class="note">Lỗi khi lưu: {html.escape(str(e))}</div>'), code=500)


def start(cfg=None, executor=None, scanner=None, port=None, open_browser=False):
    _ctx.update({"cfg": cfg, "executor": executor, "scanner": scanner})
    port = port or int(os.environ.get("DASHBOARD_PORT", "8765"))
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    print(f"📊 Dashboard: {url}  (Tổng quan · Chiến lược · Báo cáo · Cài đặt)")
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
