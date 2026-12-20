# CHANGELOG — MEXC TURBO

## v6.0 — production (21/12/2026)
- Khóa live 2 lớp: `TRADE_MODE=live` yêu cầu `LIVE_ACK=TOI_HIEU_RUI_RO`; kiểm tra cấu hình khi khởi động và trong `--check`.
- Kiểm tra lệch đồng hồ so với MEXC (chặn live nếu lệch >10 giây).
- Log xoay vòng `logs/tool.log` (5MB × 5); mọi thông báo đều vào log.
- API: GET tự thử lại 3 lần khi 429/5xx/timeout; POST đặt lệnh không bao giờ tự thử lại (tránh lệnh trùng).
- Đối chiếu vị thế sàn khi khởi động live: nhận quản lý vị thế mở từ phiên trước, trailing tắt cho vị thế adopted.
- Dashboard: `/api/health`, nút DỪNG KHẨN CẤP (tắt AUTO), token tùy chọn `DASHBOARD_TOKEN` cho thao tác POST.
- Đếm ngược 10 giây trước khi vào live.
- `run_production.bat`: tự khởi động lại khi crash (tối đa 10 lần, cách 15 giây).
- `check.bat` kiểm tra Python ≥3.9.
- Gồm toàn bộ v5.1: tay bóng Min60 elite-12, A/B thoát lệnh trong sổ bóng, ghi nến M1 theo tháng vào `candles/`, verdict ngược xu hướng + khóa giờ.

## v5.0 — lớp học từ paper (20/12/2026, PR #3)
- Sổ bóng band-slots + verdict chốt ngưỡng 65/70; tay ngược strict 3/3 bóng.
- Funding guard, watchdog + heartbeat + runbook SU-CO.md.
- Trần notional, hệ số vol, giảm rủi ro theo drawdown; trailing/BE/partial mặc định tắt theo kiểm chứng.
- Kiểm chứng: M1 31 ngày ngưỡng 65 PF 1.20 / 70 PF 1.04; rủi ro mặc định 0.5%.
- Hotfix: f-string lồng nhau gây SyntaxError trên Python <3.12.

## v4.x — đa khung (20/12/2026)
- M1/M3/M5 đánh chính + bias M15/M60/H4, điểm vào lệnh ≥70, cổng xác nhận M60, F7/F8.

## v3 — 100 chiến lược (20/12/2026)
- Thư viện 100 chiến lược / 12 họ, đồng thuận theo họ, bộ elite Min60 PF 1.25/180 ngày.

## v2 — dashboard (20/12/2026, PR #1, #2)
- Dashboard web local: tab Cài đặt (điền API) + Báo cáo chi tiết; nhật ký lệnh.
