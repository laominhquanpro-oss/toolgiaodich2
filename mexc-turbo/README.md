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
| 🔎 Tự tìm lệnh | **3 chiến lược chạy song song** — EMA cross, Donchian breakout, RSI/Bollinger mean-reversion — chỉ vào lệnh khi **≥2 đồng thuận** trong 15 phút, chỉ trên nến **đã đóng** (không repaint) |
| ⚡ Vào lệnh nhanh | Phím tắt F1/F2 đặt lệnh market qua API (~0.2 giây), luôn kèm **SL/TP** (ATR) |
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
WATCHLIST=BTC_USDT,ETH_USDT,SOL_USDT,...
TIMEFRAME=Min5            # khung tín hiệu: Min1/Min5/Min15/...
RISK_PCT=1.0              # rủi ro tối đa 1% vốn cho mỗi lệnh (nên 0.5–2%)
MAX_MARGIN_PCT=40         # trần dùng margin/lệnh
MAX_CONCURRENT=3          # tối đa 3 lệnh cùng lúc
DAILY_MAX_LOSS_PCT=5      # lỗ 5% vốn đầu ngày -> NGỪNG giao dịch ngày hôm đó
COOLDOWN_MIN=15           # nghỉ 15 phút sau mỗi lệnh cùng cặp
LEVERAGE=5                # đòn bẩy (nên 3–10 cho an toàn)
MARGIN_MODE=isolated      # cách ly: lỗ chỉ trong từng lệnh
SL_ATR=1.5                # Stop-Loss = 1.5 × ATR(14)
TP_ATR=2.4                # Take-Profit = 2.4 × ATR(14)  (RR ≈ 1.6)

# --- Đa chiến lược + đồng thuận ---
STRATEGIES=ema,breakout,meanrev   # 3 chiến lược chạy song song
MIN_AGREE=2                       # phải ≥2 cùng hướng mới vào lệnh
CONFIRM_WINDOW_MIN=15             # phiếu có hiệu lực 15 phút
```

**Lần đầu:** giữ `TRADE_MODE=paper` → chạy ít nhất 1–2 ngày, xem tín hiệu & phím tắt
hoạt động ổn rồi mới đổi `TRADE_MODE=live`.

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

## 🧠 Chiến lược: 3 + đồng thuận (tóm tắt)

**3 chiến lược chạy song song trên cùng bộ nến:**

| # | Chiến lược | Cách nhận ra | Sống ở thị trường nào |
|---|---|---|---|
| 1 | `ema` — bám xu hướng | EMA(9) cắt EMA(21) đúng hướng EMA(50), RSI 48–72/28–52, vol ok | Trend mạnh |
| 2 | `breakout` — bùng nổ | Nến đóng vượt biên **Donchian(20)** + vol ≥ trung bình 20 | Trước/sau cú phá vỡ |
| 3 | `meanrev` — lội dòng | RSI ≤30/≥70 + đóng ngoài dải Bollinger(20,2) **khi ADX ≤ 25** | Đi ngang (tự NGỪNG khi trend) |

**Quy tắc vào lệnh: ≥ `MIN_AGREE` (mặc định 2) chiến lược báo CÙNG HƯỚNG trên cùng cặp
trong `CONFIRM_WINDOW_MIN` (15) phút** — chỉ 1 phiếu lẻ = bỏ qua (xem log `[phiếu] ema/2 ...`).
SL/TP lấy phương án **bảo thủ nhất** (SL rộng nhất) trong các phiếu đồng thuận, luôn ép RR ≥ 1.3.

**Bảo vệ vốn:** sizing mất đúng `RISK_PCT` % nếu chạm SL → không cần đoán đúng,
chỉ cần tuân thủ. Cộng thêm: trần lỗ ngày tự NGỪNG, cooldown chống “nghiện lệnh”,
tối đa 3 lệnh, đòn bẩy thấp, vốn cách ly từng lệnh.

**Luôn có SL/TP:** tool gắn SL/TP ngay lúc vào lệnh; nếu sàn không nhận SL/TP gắn kèm
thì tự chuyển sang **lệnh kích hoạt (plan order)**; nếu vẫn lỗi → báo ngay trên Telegram
để bạn vào app đặt tay (không bao giờ im lặng để position trần).

---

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
├── tg.py           # gửi/nhận Telegram
├── hotkeys.py      # phím tắt Windows
├── .env.example    # bản mẫu cấu hình
├── requirements.txt
├── run.bat         # chạy nhanh (Windows)
└── check.bat       # kiểm tra nhanh (Windows)
```

*Chúc giao dịch kỷ luật và an toàn. 🍀*
