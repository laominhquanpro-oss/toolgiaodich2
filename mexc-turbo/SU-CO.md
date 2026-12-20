# Runbook sự cố — MEXC TURBO

Khi tool báo WATCHDOG hoặc nghi ngờ mất kết nối, làm theo thứ tự:

## 1. Mất feed / mất mạng khi đang có lệnh LIVE
1. Mở app/web MEXC ngay, xem vị thế còn đó không, SL/TP còn gắn không.
2. Nếu SL/TP biến mất: đặt SL tay ngay trong app (mức SL tool đã báo qua Telegram/console lúc vào lệnh).
3. Tool đã tự TẮT AUTO khi mất feed >5 phút — không tự đóng lệnh. Quyết định đóng/giữ là của bạn.
4. Khi mạng ổn định: kiểm tra `heartbeat.json` (ts mới trong 1 phút), chạy `python main.py --check`, rồi mới bật lại AUTO bằng F5 hoặc `/auto on`.

## 2. Tool treo / cửa sổ console đứng im
1. Kiểm tra `heartbeat.json`: nếu `ts` cũ hơn 2 phút, tool đã treo.
2. Ctrl+C, chạy lại `.\run.bat`. Sổ bóng và nhật ký tự khôi phục từ file (shadow_open.json, trades.jsonl).
3. Vị thế paper đang mở lúc treo sẽ mất (paper không lưu vị thế qua restart) — chỉ ảnh hưởng mô phỏng.

## 3. API lỗi liên tục / bị sàn từ chối lệnh
1. Tool tắt AUTO sau 3 vòng lỗi liên tiếp. Đọc thông báo lỗi trong console.
2. Kiểm tra: API key còn hạn không, IP whitelist, quyền futures, số dư.
3. Bấm "Kiểm tra API" trong tab Cài đặt. Chỉ bật lại AUTO khi kiểm tra xanh.

## 4. Vị thế trên sàn mà tool không quản lý
Thông báo "Đối chiếu" nghĩa là có vị thế mở ngoài tool (mở tay/app khác). Tool không trailing/ghi nhật ký cho vị thế đó. Đóng tay hoặc để nguyên theo ý bạn; muốn tool quản lý thì đóng rồi để tool tự vào lại.

## 5. Drill trước khi live (làm 3 bài này ở paper trước)
- [ ] Rút mạng 6 phút khi đang có lệnh paper: watchdog phải báo + tắt AUTO.
- [ ] Đóng cửa sổ tool giữa lệnh paper rồi mở lại: dashboard + sổ bóng vẫn đúng.
- [ ] Nhập sai API Secret rồi bấm Kiểm tra API: phải báo lỗi rõ, không treo.

## Nguyên tắc
- Mất mạng ≠ đóng lệnh tự động. SL/TP trên sàn (plan order) vẫn bảo vệ vị thế khi tool offline — đó là lý do tool gắn SL/TP phía sàn.
- Không bật lại AUTO chỉ vì "chắc ổn rồi": chạy `--check` xanh trước.
