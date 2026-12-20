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
| 🔎 Tự tìm lệnh | **8 chiến lược + lọc regime thị trường** (TREND/RANGE/VOLATILE bằng ADX + EMA50 + ATR) — vào lệnh khi **≥2 đồng thuận** hoặc 1 chiến lược điểm ≥82, chỉ trên nến **đã đóng** (không repaint) |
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
TIMEFRAME=Min15           # khung tín hiệu (v2 mặc định Min15 — Min5 backtest âm mọi chiến lược)
RISK_PCT=1.0              # rủi ro tối đa 1% vốn/lệnh (live nên cân nhắc 0.5%)
MAX_MARGIN_PCT=40         # trần dùng margin/lệnh
MAX_CONCURRENT=3          # tối đa 3 lệnh cùng lúc
DAILY_MAX_LOSS_PCT=5      # lỗ 5% vốn đầu ngày -> NGỪNG giao dịch ngày hôm đó
COOLDOWN_MIN=15           # nghỉ 15 phút sau mỗi lệnh cùng cặp
LEVERAGE=5                # đòn bẩy (nên 3–10)
MARGIN_MODE=isolated      # cách ly: lỗ chỉ trong từng lệnh
SL_ATR=1.5                # Stop-Loss = 1.5 × ATR(14)
TP_ATR=2.4                # Take-Profit = 2.4 × ATR(14) (RR ≈ 1.6)

# --- Đa chiến lược + đồng thuận + regime (v2) ---
# 8 chiến lược có sẵn: ema,breakout,pullback,macd,supertrend,squeeze,meanrev,stoch
STRATEGIES=pullback,meanrev,supertrend,ema   # mặc định theo backtest 20/12/2026
MIN_AGREE=2               # ≥2 chiến lược cùng hướng mới vào lệnh
SINGLE_STRONG=82          # hoặc 1 chiến lược điểm ≥82 khớp regime mạnh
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

## 🧠 Chiến lược: 8 chiến lược + regime + đồng thuận (v2)

**3 chiến lược chạy song song trên cùng bộ nến:**

Tool xác định **regime** trước bằng ADX(14) + độ dốc EMA50 + ATR: `TREND_UP / TREND_DOWN / RANGE / VOLATILE` (VOLATILE = đứng ngoài).

| # | Chiến lược | Cách nhận ra | Regime |
|---|---|---|---|
| 1 | `ema` | EMA(9) cắt EMA(21) đúng hướng EMA(50), RSI + volume | TREND |
| 2 | `breakout` | Đóng vượt Donchian(20) ≥0.15 ATR + vol ≥1.3× trung bình | TREND |
| 3 | `pullback` | Giá hồi về EMA21 rồi đóng cắt ngược qua EMA9, RSI quay đầu | TREND |
| 4 | `macd` | MACD histogram đổi dấu cùng phía 0 và xu hướng EMA50 | TREND |
| 5 | `supertrend` | Supertrend(10,3) lật chiều + volume không yếu | TREND |
| 6 | `squeeze` | Bollinger nén (bandwidth phân vị thấp) rồi đóng bung ngoài dải + volume | Thoát nén |
| 7 | `meanrev` | RSI ≤30/≥70 + đóng ngoài Bollinger, chốt về giữa dải | RANGE |
| 8 | `stoch` | Stochastic cắt lên từ <22 / cắt xuống từ >78 | RANGE |

**Quy tắc vào lệnh:** ≥ `MIN_AGREE` (mặc định 2) chiến lược đồng thuận cùng hướng trong
`CONFIRM_WINDOW_MIN` (15) phút, **hoặc** 1 chiến lược đạt điểm ≥ `SINGLE_STRONG` (82) và khớp
regime mạnh. SL/TP tính lại tại thời điểm vào lệnh (SL bảo thủ nhất trong các phiếu), luôn ép RR ≥ 1.3.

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
tab **Cài đặt** điền API MEXC/Telegram + thông số (lưu vào `.env`, có nút kiểm tra API);
tab **Báo cáo** xem win%/PF/PnL/R/MaxDD, đường vốn, hiệu quả theo chiến lược/cặp/regime,
lịch sử lệnh và vị thế đang mở. Mọi lệnh đóng tự ghi vào `trades.jsonl`.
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
├── strategy.py     # chỉ báo EMA/RSI/ATR + sinh tín hiệu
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
