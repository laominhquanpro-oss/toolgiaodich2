# 🚀 MEXC TURBO — Tool giao dịch Futures MEXC

Tool tự chạy trên **máy Windows của bạn**: tự quét thị trường tìm tín hiệu, tự vào lệnh,
bạn **bấm phím tắt** hoặc **điều khiển qua Telegram** — mọi lệnh/biến động gửi ngay về Telegram.

> ## ⚠️ ĐỌC TRƯỚC (thành thật)
> - **Không có công cụ nào đảm bảo "chắc thắng".** Bất kỳ ai cam kết thắng 100% đều lừa bạn.
>   Thị trường luôn có xác suất thua; tool này giúp bạn **vào lệnh nhanh, kỷ luật và
>   kiểm soát rủi ro** (cắt lỗ tự động, chặn lỗ ngày, giới hạn khối lượng) — phần thắng/thua
>   còn phụ thuộc vào chiến lược + quản lý vốn + kỷ luật của bạn.
> - Giao dịch futures có đòn bẩy có thể **mất toàn bộ số tiền trong vị thế**, thậm chí hơn vốn.
>   Chỉ dùng tiền bạn chấp nhận mất được.
> - Tool chạy **trên máy bạn**, bạn giữ API key — không gửi key cho bất kỳ ai.
> - Tôn trọng điều khoản của MEXC và pháp luật tại nơi bạn sống.

---

## ✨ Tính năng

| Nhóm | Chi tiết |
|---|---|
| 🔎 Tự tìm lệnh | **100 chiến lược / 12 họ** bắn trên **M1/M3/M5**, khung lớn M15/M60/H4 làm bias + xác nhận M60; điểm vào lệnh 0–100, chỉ vào khi **điểm ≥70**, chỉ trên nến **đã đóng** (không repaint). Sổ bóng ghi lệnh ảo các vùng điểm 60–69,9 để chốt ngưỡng bằng dữ liệu paper thật |
| ⚡ Vào lệnh nhanh | Phím tắt F1/F2 đặt lệnh market qua API (~0.2 giây), luôn kèm **SL/TP** (ATR) |
| 🖥️ Dashboard | Trang web local `http://127.0.0.1:8765`: **tab Cài đặt** điền API/Telegram, **tab Báo cáo** xem win%/PF/PnL/đường vốn/lịch sử lệnh |
| 📱 Telegram | Nhận thông báo + ra lệnh từ điện thoại: `/long /short /close /status ...` |
| 🛡️ Quản trị rủi ro | Rủi ro %/lệnh, trần margin, tối đa N lệnh, **nghỉ giao dịch khi lỗ ngày đạt ngưỡng**, cooldown giữa 2 lệnh |
| 🧪 Mô phỏng | Chế độ **PAPER** (mặc định): chạy y hệt nhưng không đụng tiền thật — dùng để test |
| 🔁 Tự động | AUTO BẬT: tín hiệu符合条件 → tự vào lệnh. AUTO TẮT: chỉ báo tín hiệu, bạn tự bấm |

---

## 📦 Yêu cầu

- Windows 10/11 (phím tắt). macOS/Linux: chạy được phần Telegram + tự động, thiếu phím tắt PC.
- Python 3.10+ ([python.org](https://www.python.org/downloads/) — nhớ tick **Add Python to PATH** khi cài)
- Tài khoản MEXC có **KYC** (bắt buộc với quyền Futures API) + Telegram

## 🛠️ Cài đặt (5 phút)

```bat
:: 1. Mở cmd trong thư mục này rồi cài thư viện
pip install -r requirements.txt

:: 2. Tạo file cấu hình từ bản mẫu
copy .env.example .env
::    rồi mở .env bằng Notepad và điền thông tin (xem mục dưới)

:: 3. Kiểm tra mọi thứ (không đặt lệnh thật)
python main.py --check

:: 4. Chạy tool
python main.py
```

Hoặc bấm đúp `check.bat` để kiểm tra, `run.bat` để chạy.

### Bước A — Lấy API Key MEXC

1. Đăng nhập mexc.com → ảnh đại diện → **API Management** → *Create*.
2. Quyền chọn: **Futures/Trade (đặt lệnh)** + **Đọc tài khoản/vị thế**.
   ❌ **Tuyệt đối KHÔNG cấp quyền Rút tiền (Withdraw).**
3. (Khuyến nghị) **Bind IP** của bạn — key không bind IP hết hạn sau **90 ngày**.
4. ⚠️ Tài khoản phải **đã KYC xong** thì Futures API mới hoạt động.
5. Copy `Access Key` + `Secret Key` vào `.env` (`MEXC_API_KEY`, `MEXC_API_SECRET`).

### Bước B — Tạo Telegram Bot (2 phút)

1. Vào Telegram, nhắn **@BotFather** → gõ `/newbot` → đặt tên → nhận **token**.
2. Dán token vào `.env` → `TG_BOT_TOKEN=...`
3. **Nhắn cho bot của bạn một tin bất kỳ** (vd: `hello`).
4. Chạy `python main.py --getchat` → nó in ra `TG_CHAT_ID=...` → điền vào `.env`.
5. Giờ nhắn `/help` cho bot sẽ thấy bảng lệnh.

### Bước C — Cấu hình `.env` (quan trọng)

```env
TRADE_MODE=paper          # paper = mô phỏng (MẶC ĐỊNH) | live = lệnh thật
AUTO_TRADE=true           # tự vào lệnh khi có tín hiệu
PAPER_BALANCE=1000        # vốn mô phỏng khi chạy paper
WATCHLIST=BTC_USDT,ETH_USDT,SOL_USDT
TIMEFRAME=Min60           # khung tín hiệu (v3 mặc định Min60 — bộ elite backtest tốt nhất)
RISK_PCT=1.0              # rủi ro tối đa 1% vốn/lệnh (live nên cân nhắc 0.5%)
MAX_MARGIN_PCT=40         # trần dùng margin/lệnh
MAX_CONCURRENT=3          # tối đa 3 lệnh cùng lúc
DAILY_MAX_LOSS_PCT=5      # lỗ 5% vốn đầu ngày -> NGỪNG giao dịch ngày hôm đó
COOLDOWN_MIN=15           # nghỉ 15 phút sau mỗi lệnh cùng cặp
LEVERAGE=5                # đòn bẩy (nên 3–10)
MARGIN_MODE=isolated      # cách ly: lỗ chỉ trong từng lệnh
SL_ATR=1.5                # Stop-Loss = 1.5 × ATR(14)
TP_ATR=2.4                # Take-Profit = 2.4 × ATR(14) (RR ≈ 1.6)

# --- 100 chiến lược / 12 họ + đồng thuận theo họ + regime (v3) ---
# Mặc định: bộ ELITE 12 chiến lược từ backtest v3. STRATEGIES=all để bật cả 100.
STRATEGIES=vol_contraction_expansion,squeeze_15,ema_12_26,golden_cross,ichimoku_cloud,adx_di_cross,macd_zero,squeeze_25,bos_swing,news_fade,tema_cross,bb_breakout
MIN_AGREE=2               # ≥2 HỌ khác nhau đồng thuận mới vào lệnh
SINGLE_STRONG=82          # hoặc 1 họ điểm ≥82 + regime mạnh
CONFIRM_WINDOW_MIN=15     # phiếu có hiệu lực 15 phút
```

**Lần đầu:** giữ nguyên cấu hình trên, `TRADE_MODE=paper` → chạy 1–2 tuần, xem tab Báo cáo trên dashboard rồi mới cân nhắc `TRADE_MODE=live`. Đừng đổi TIMEFRAME/STRATEGIES giữa đợt paper — kết quả sẽ không so được với backtest.

> 💡 Không cần sửa `.env` bằng tay: chạy tool rồi mở tab **Cài đặt** trên dashboard để điền API và thông số.

---

## ⌨️ Phím tắt (Windows)

| Phím | Hành động |
|---|---|
| **F1** | 🟢 Vào LONG (cặp đang chọn, sizing theo % rủi ro, kèm SL/TP) |
| **F2** | 🔴 Vào SHORT |
| **F3** | ✋ Đóng lệnh của cặp đang chọn |
| **F4** | 🛑 Đóng TẤT cả vị thế (cứu hộ) |
| **F5** | ⚡ Bật/tắt AUTO tự vào lệnh |
| **F6** | 📊 Gửi trạng thái về Telegram/console |

- Cặp lệnh nhanh mặc định `SYMBOL=BTC_USDT`, đổi bằng lệnh Telegram `/sym ETH_USDT`.
- Phím hỏng? Chạy file bằng **Run as Administrator** (thư viện `keyboard` đôi khi cần quyền admin),
  hoặc sửa `HK_LONG=F2` … trong `.env`.

## 📱 Lệnh Telegram

```
/help     bảng lệnh này
/status   tổng quan: chế độ, AUTO, số dư, vị thế
/pos      danh sách vị thế chi tiết
/balance  số dư
/long BTC_USDT        mở LONG (tự tính khối lượng theo RISK_PCT)
/short SOL_USDT 20    mở SHORT, 20 hợp đồng (chỉ định vol)
/close BTC_USDT       đóng lệnh cặp đó      /close all = đóng tất cả
/auto on|off          bật/tắt tự động vào lệnh
/sym ETH_USDT         đổi cặp cho phím tắt F1–F4
/mode paper|live      đổi chế độ (live cần API key)
/risk 1.5             rủi ro 1.5% vốn/lệnh
```

> Bot chỉ nhận lệnh từ `TG_CHAT_ID` đã cấu hình — người khác nhắn sẽ bị bỏ qua.

---

## 🧠 Chiến lược: 100 chiến lược × 12 họ × regime (v3)

**3 chiến lược chạy song song trên cùng bộ nến:**

Tool xác định **regime** trước bằng ADX(14) + độ dốc EMA50 + ATR: `TREND_UP / TREND_DOWN / RANGE / VOLATILE` (VOLATILE = đứng ngoài).
Thư viện gồm **100 chiến lược thuộc 12 họ**, mỗi họ nhiều cách đánh khác nhau cho cùng một trạng thái thị trường:

| Họ | Số lượng | Cách đánh tiêu biểu |
|---|---|---|
| trend | 10 | EMA cross 6 cặp, ribbon, Hull, TEMA, golden cross |
| momentum | 12 | MACD 3 biến thể, Supertrend 3 biến thể, ADX/DI, Aroon, PSAR, Chandelier |
| breakout | 13 | Donchian/Turtle 10/20/55, Keltner, squeeze, NR7, inside bar, retest |
| pullback | 8 | Hồi EMA21/50/VWAP/EMA200, Fibonacci 38.2/50/61.8, cờ |
| structure | 6 | Ichimoku, BOS, quét thanh khoản, order block, engulfing |
| meanrev | 17 | RSI/Stochastic/CCI/MFI/Williams, Bollinger, VWAP lệch, pivot, %B |
| news | 12 | Đánh tin: đi theo/fade/retest nến tin, ATR spike, gap, climax, capitulation |
| divergence | 3 | Phân kỳ RSI/MACD/OBV |
| pattern | 5 | Soldiers/crows, hammer, marubozu, tweezer, doji |
| stat | 6 | Z-score, kênh hồi quy, slope, KAMA thích ứng |
| session | 4 | Phá biên phiên Á→London, Âu→NY, fade phiên Á, ORB |
| composite | 4 | Căn chỉnh xu hướng 5 yếu tố, bỏ phiếu chỉ báo, chuyển đổi theo regime |

Xem toàn bộ thư viện + mô tả từng chiến lược ở tab **Chiến lược** trên dashboard.

**Quy tắc vào lệnh (đồng thuận theo HỌ):** phiếu gom theo họ — nhiều biến thể tương quan của
cùng một họ chỉ tính 1 phiếu họ. Vào lệnh khi ≥ `MIN_AGREE` (mặc định 2) **họ khác nhau** đồng
thuận cùng hướng, **hoặc** 1 họ đạt điểm ≥ `SINGLE_STRONG` (82) với regime mạnh. SL/TP tính lại
tại thời điểm vào lệnh, luôn ép RR ≥ 1.3.

**Bảo vệ vốn:** sizing mất đúng `RISK_PCT` % nếu chạm SL → không cần đoán đúng,
chỉ cần tuân thủ. Cộng thêm: trần lỗ ngày tự NGỪNG, cooldown chống “nghiện lệnh”,
tối đa 3 lệnh, đòn bẩy thấp, vốn cách ly từng lệnh.

**Luôn có SL/TP:** tool gắn SL/TP ngay lúc vào lệnh; nếu sàn không nhận SL/TP gắn kèm
thì tự chuyển sang **lệnh kích hoạt (plan order)**; nếu vẫn lỗi → báo ngay trên Telegram
để bạn vào app đặt tay (không bao giờ im lặng để position trần).

---

## 📊 Kết quả backtest v2 (20/12/2026)

Dữ liệu MEXC thật BTC/ETH/SOL, phí taker 0.02% + trượt giá 0.01%/chiều (`python backtest.py --tf Min15 --days 90`):

| Khung | Chiến lược tốt nhất | PF | Ghi chú |
|---|---|---|---|
| Min5 | supertrend | 0.94 | Mọi chiến lược đều âm — tránh Min5 |
| Min15 | pullback | 1.12 | Test 30% cuối PF 1.68 |
| Min60 | squeeze | 1.24 | Ổn định cả train/test |

Cấu hình mặc định (Min15, pullback+meanrev+supertrend+ema): 382 lệnh/90 ngày, PF 1.16, MaxDD 29% ở rủi ro 1%/lệnh.
⚠️ Phần train PF 0.93, phần test PF 1.71 — chưa chứng minh bền vững. Chạy paper 1–2 tuần trước khi live.

## 🖥️ Dashboard (cài đặt + báo cáo)

Chạy `python main.py` là dashboard tự mở tại **http://127.0.0.1:8765** (chỉ trên máy bạn):
tab **Tổng quan** xem regime live từng cặp + vị thế đang mở (tự làm mới 20s);
tab **Chiến lược** xem bảng xếp hạng 100 chiến lược theo backtest + thư viện theo họ;
tab **Cài đặt** điền API MEXC/Telegram + thông số (lưu vào `.env`, có nút kiểm tra API);
tab **Báo cáo** xem win%/PF/PnL/R/MaxDD, đường vốn, hiệu quả theo chiến lược/cặp/regime,
lịch sử lệnh. Mọi lệnh đóng tự ghi vào `trades.jsonl`.
Chạy riêng dashboard: `python dashboard.py`. Tắt dashboard: `python main.py --no-dashboard`.

## 🧪 Kiểm tra & xử lý sự cố

| Lỗi | Nguyên cách xử lý |
|---|---|
| `--check` lỗi “ký API” | Đồng hồ máy lệch quá 10 giây? Đặt giờ tự động. Key sai quyền/sai chữ? Tạo lại key (có KYC) |
| Key hết hạn sau 90 ngày | Key chưa bind IP — vào API Management gia hạn + bind IP |
| `Contract not allow place order` | Cặp đó tắt API trading — đổi cặp (xem `apiAllowed` trong `--check`) |
| Phím tắt không bấm | Chạy Administrator; thử sửa phím khác trong `.env` |
| Không nhận chat id | Nhắn cho bot trước rồi chạy `python main.py --getchat` |
| Muốn chắc chắn chưa lệnh thật | `--check` không bao giờ đặt lệnh thật; mọi thứ chỉ “thật” khi `TRADE_MODE=live` |

**Lưu ý:** MEXC thỉnh thoảng bảo trì endpoint đặt lệnh (theo change-log của họ) — tool sẽ
báo lỗi API trên Telegram/console; giữ app MEXC làm nguồn dự phòng để đóng lệnh tay.

---

## 🗂️ Cấu trúc thư mục

```
mexc-turbo/
├── main.py         # khởi động, vòng quet, --check, --getchat
├── config.py       # đọc .env
├── mexc_api.py     # client REST MEXC (ký HMAC, làm tròn theo contract)
├── strategy.py     # chỉ báo + regime + scanner đồng thuận theo họ
├── strategies_lib.py # thư viện 100 chiến lược / 12 họ
├── backtest_results.json # kết quả backtest (dashboard đọc để xếp hạng)
├── risk.py         # sizing, chặn lỗ ngày, cooldown
├── executor.py     # vào/đóng lệnh, SL/TP, paper, giám sát
├── dashboard.py    # dashboard web local: tab Cài đặt + Báo cáo
├── journal.py      # nhật ký lệnh -> trades.jsonl
├── backtest.py     # backtest dữ liệu MEXC thật
├── tg.py           # gửi/nhận Telegram
├── hotkeys.py      # phím tắt Windows
├── .env.example    # bản mẫu cấu hình
├── requirements.txt
├── run.bat         # chạy nhanh (Windows)
└── check.bat       # kiểm tra nhanh (Windows)
```

*Chúc giao dịch kỷ luật và an toàn. 🍀*


## 🎯 Đa khung v4: M1/M3/M5 đánh chính + chấm điểm ≥70

- **Khung đánh chính M1/M3/M5**: 100 chiến lược bắn tín hiệu trên 3 khung này (M3 gộp từ M1).
- **Khung bổ trợ M15/M60/H4**: chỉ tạo *bias* xu hướng lớn (-100..+100), không tự vào lệnh.
- **Điểm vào lệnh 0–100** = 55% điểm chiến lược (3 họ mạnh nhất) + 15% độ rộng đồng thuận họ
  + 20% bias khung lớn + 10% sức mạnh regime M5. Chỉ vào lệnh khi **điểm ≥ `SCORE_THRESHOLD` (70)**,
  bias không chống mạnh, SL đủ xa thắng phí (`MIN_SL_BPS`).
- SL/TP neo ATR M5 nhân `SL_SCALE`/`TP_SCALE` (mặc định ×2 — backtest cho thấy SL hẹp chết phí).
- **Phím lệnh**: F1 LONG · F2 SHORT · F3 đóng · F4 đóng tất cả · F5 AUTO · F6 trạng thái ·
  **F7 xem điểm vào lệnh · F8 tạm dừng/tiếp tục quét**.
- Backtest đa khung 30 ngày M1 (BTC/ETH/SOL, phí taker): ngưỡng 70 + SL/TP ×2 → PF 1.04
  (test 1.12); ngưỡng 65 → PF 1.16 (test 1.18). Chạy lại: `python backtest_mtf.py`.
- Tắt đa khung: `MTF_MODE=false` (quay về đơn khung Min60 + bộ elite).

## 🧠 v5: lớp học từ paper + bảo vệ vận hành

- **Sổ bóng (band slots)**: mọi tín hiệu ≥60 điểm được ghi thành lệnh ảo theo 3 vùng
  60–64.9 / 65–69.9 / ≥70 (cùng SL/TP×2, cùng phí, khớp open nến sau). Tab Báo cáo hiện
  PF từng vùng + kết luận chốt ngưỡng theo tiêu chí đặt trước (≥50 lệnh/lớp, PF ≥1.15,
  MaxDD ≤15%). Lệnh thật vẫn giữ ngưỡng 70 cho tới khi sổ bóng đủ dữ liệu.
- **Tay ngược xu hướng strict 3/3 (bóng riêng)**: cực đoan z≥2.2 + RSI ≤18/≥82 + chạm
  Bollinger 2.5σ trên M5, trigger sweep/engulfing M3/phân kỳ RSI, cổng M60. Chỉ ghi
  `counter_shadow.jsonl`, không vào lệnh thật.
- **Trọng số họ thích ứng**: tính từ sổ bóng, chỉ hiển thị tham khảo — chưa áp vào điểm thật.
- **Funding guard**: đọc funding MEXC công khai; `FUNDING_GUARD=block` chặn mở lệnh ngược
  funding cực đoan (≥0.05%) trong 30 phút trước kỳ funding.
- **Watchdog**: feed giá cũ >90s cấm mở lệnh mới; mất feed >5 phút hoặc 3 vòng lỗi liên tiếp
  → tắt AUTO + cảnh báo lặp; `heartbeat.json` cập nhật mỗi vòng; đối chiếu vị thế sàn vs tool.
  Quy trình sự cố: xem `SU-CO.md`.
- **Quản trị vốn**: trần notional 4×/lệnh, 8× danh mục; hệ số vol theo ATR% M60 (0.5–1.25);
  giảm rủi ro ×0.5 khi drawdown >8%, ×0.25 khi >12%; trần rủi ro cùng hướng 2.5%.
- **Trailing/hòa vốn/chốt 50%**: có sẵn (`TRAIL_MODE=be|atr|partial`) nhưng mặc định TẮT —
  chỉ bật khi backtest/paper chứng minh thắng SL/TP cố định.
- **Nhật ký giàu hơn**: mỗi lệnh đóng ghi họ + điểm từng họ + giờ UTC + ATR% + funding;
  Báo cáo có PF theo họ / vùng điểm / phiên / giờ UTC. Lệnh live đóng qua SL/TP cũng tự ghi nhật ký.
- Dữ liệu quan trọng (`trades.jsonl`, `shadow.jsonl`, `counter_shadow.jsonl`, `backup/`) giữ vĩnh viễn
  trên máy; `.gitignore` chặn đẩy các file này + `.env` lên GitHub.
- **Kiểm chứng v5 (20/12/2026)**: M1 thật 31 ngày — ngưỡng 65 PF 1,20 (train 1,29/test 1,10),
  ngưỡng 70 PF 1,04; cao nguyên ngưỡng 63–69, vách đá ở 70+ (tâm 65–66). Trailing/BE làm
  giảm kỳ vọng (−0,02 đến −0,04R/lệnh) nên vẫn tắt; chốt 50% tại 1,5R là biến thể duy nhất
  không hại nhưng chưa đủ chuẩn bật. Funding thật ≈ −0,0001R/lệnh (không đáng kể ở khung nhỏ).
  MEXC chỉ giữ ~31 ngày nến M1; bản M5-proxy 180 ngày cho PF 0,82–0,85 (chỉ tháng 12 dương) —
  cảnh báo lợi thế khung nhỏ có thể là chế độ thị trường, vì vậy paper + sổ bóng là trọng tài
  cuối cùng, và Min60 elite (PF 1,25/180 ngày) là phương án dự phòng có bằng chứng dài hạn tốt nhất.
  Rủi ro mặc định hạ xuống 0,5%/lệnh (DD backtest 26,9% ở 1%).

## 🔬 v5.1: đối chứng trực tiếp + tự xây dữ liệu dài hạn

- **Tay bóng Min60 elite-12**: chạy song song hệ M1/M3/M5 trên cùng dữ liệu thật
  (đồng thuận họ trên Min60, khớp open M1 kế tiếp, thoát xét trên M1). Tab Báo cáo
  hiện PF elite cạnh sổ bóng khung nhỏ — sau 4–8 tuần, hệ nào thắng trên cùng
  giai đoạn thì hệ đó được xét tiền thật.
- **A/B thoát lệnh trong sổ bóng**: mỗi lệnh bóng tính cả hai kiểu thoát —
  SL/TP cố định và chốt 50% tại 1,5R + hòa vốn — trên cùng một lệnh. Chỉ bật
  partial khi chênh kỳ vọng ≥ +0,02R qua ≥50 lệnh kích hoạt.
- **Ghi nến M1 vĩnh viễn** (`candles/{cặp}_m1.jsonl`): MEXC chỉ giữ ~31 ngày M1;
  tool tự tích lũy từ hôm nay để vài tháng nữa có dữ liệu walk-forward 90+ ngày
  thật. File này là dữ liệu quan trọng, giữ vĩnh viễn, không đẩy GitHub.
- **Kết luận tự động**: tay ngược bóng có verdict thăng cấp/khai tử (≥30 lệnh,
  PF ≥1,3 / <0,8); phiên giờ có verdict khóa giờ (≥100 lệnh/phiên, PF <0,8).

## 🏭 v6.0: chuẩn production

- **Khóa live 2 lớp**: `TRADE_MODE=live` chỉ chạy khi có API key **và**
  `LIVE_ACK=TOI_HIEU_RUI_RO` trong `.env`; khởi động live đếm ngược 10 giây.
  Kiểm tra cấu hình chạy cả khi khởi động lẫn `--check`.
- **Lệch đồng hồ**: tool đo lệch giờ máy so với MEXC; lệch >10 giây thì chặn live
  (chữ ký API chết khi đồng hồ lệch).
- **Log xoay vòng** `logs/tool.log` (5MB × 5 file): mọi thông báo, cảnh báo
  watchdog và lỗi đều có dấu vết để truy vết sau sự cố.
- **API bền**: GET tự thử lại 3 lần khi 429/5xx/timeout; POST đặt lệnh không
  bao giờ tự thử lại để tránh lệnh trùng.
- **Đối chiếu khi khởi động**: vị thế live mở từ phiên trước được nhận quản lý
  (ghi nhật ký khi đóng; trailing tắt cho vị thế adopted, kiểm tra SL/TP trên app).
- **Dashboard production**: `/api/health` (heartbeat, feed, sổ bóng, dung lượng
  dữ liệu), nút **DỪNG KHẨN CẤP** tắt AUTO ngay, `DASHBOARD_TOKEN` khóa thao tác
  POST khi mở dashboard ra mạng LAN.
- **`run_production.bat`**: tự khởi động lại khi crash (tối đa 10 lần);
  `check.bat` kiểm tra Python ≥3.9. Xem `CHANGELOG.md` để biết lịch sử phiên bản.
