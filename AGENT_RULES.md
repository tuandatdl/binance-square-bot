# AGENT RULES — Binance Square Bot (HARD-LOCKED)

Mọi agent, trợ lý AI và tác vụ tự động hoá hoạt động trong repository `binance-square-bot` **BẮT BUỘC** tuân thủ tuyệt đối các quy tắc khóa cứng dưới đây. Không được phép bỏ qua hoặc lách luật dưới bất kỳ hình thức nào.

---

## 1. Cấm tự động đăng bài trong Scheduled Tasks (Tự động hoá định kỳ)

- Các tác vụ Tự động hoá (Scheduled Tasks / Cron / Automations) **TUYỆT ĐỐI KHÔNG** được gọi skill `square-post`, không được chạy bất kỳ lệnh `post-*.mjs` nào, và không được gọi trực tiếp bất kỳ API đăng bài nào lên Binance Square.
- Mọi tác vụ định kỳ **chỉ được phép dừng lại** ở bước:
  1. Thu thập dữ liệu thị trường thật bằng `python3 scripts/fetch_market_data.py` (nếu lỗi API phải ghi log vào `logs/` và dừng ngay, tuyệt đối không bịa số liệu).
  2. Soạn bản nháp theo đúng chuẩn văn phong & minh bạch nguồn ở Mục 2 và lưu vào `queue/pending/`.
  3. Kiểm duyệt bản nháp bằng `python3 scripts/compliance_check.py <đường_dẫn_file>` cho đến khi đạt `RESULT: PASS`.
  4. Đồng bộ hàng đợi lên repo Private bằng lệnh:
     ```bash
     git add queue/pending/ && git commit -m "draft: <tên_file>" && git push
     ```
     (Chỉ stage `queue/pending/`, không commit log hay file tạm, để các khung giờ sau đối chiếu trùng lặp 12 giờ và người dùng dễ theo dõi.)
  5. Dừng lại và báo cáo đường dẫn file nháp trong `queue/pending/` để người dùng tự kiểm duyệt.

## 2. Quy chuẩn văn phong & minh bạch nguồn dữ liệu

- **Văn phong khách quan**:
  - **Cấm** viết tiêu đề hoàn toàn bằng chữ in hoa (`ALL CAPS`).
  - **Tối đa 1 dấu chấm than (`!`)** trong toàn bộ bài viết.
  - **Cấm** giật tít kiểu `"BREAKING"`, `"URGENT"` hoặc ngôn từ kích động/lùa gà.
- **Minh bạch nguồn dữ liệu nhưng không quảng bá sàn đối thủ**:
  - Số liệu giá và khối lượng giao dịch lấy từ `spot_source` ghi rõ là **Binance Spot**.
  - Số liệu Funding Rate / Open Interest lấy từ `futures_source` ngoài Binance phải gọi ngắn gọn, trung lập là **`market perp funding`** / **`perp OI`** — tuyệt đối **không gọi nhầm là Binance Futures** và **không nhắc tên quảng bá sàn đối thủ**.

## 3. Điều kiện bắt buộc để đăng bài (`square-post`)

- Chỉ được phép gọi skill `square-post` (hoặc script đăng bài tương ứng) khi và chỉ khi **người dùng chủ động nhắn lệnh xác nhận đích danh tên file nháp** (ví dụ: `queue/pending/2026-12-26_2030_us_session_watchlist.md`) trong khung chat trực tiếp.
- Trước khi đăng, phải đảm bảo file nháp tồn tại trong `queue/pending/` và vượt qua `python3 scripts/compliance_check.py <file>`.

## 4. Quy tắc bảo mật tuyệt đối (API Key & Secrets)

- Chỉ được đọc `BINANCE_SQUARE_OPENAPI_KEY` từ:
  - Biến môi trường `BINANCE_SQUARE_OPENAPI_KEY`, hoặc
  - File cấu hình cục bộ `~/.config/binance-square/openapi-key`.
- **KHÔNG BAO GIỜ** truyền API key qua tham số dòng lệnh (CLI flags/arguments).
- **KHÔNG BAO GIỜ** in ra màn hình, ghi vào file log (`logs/`), ghi vào bản nháp, hoặc commit/push API key lên Git.
- Không yêu cầu người dùng dán API key trực tiếp dưới dạng văn bản thuần khi không cần thiết.

## 5. Quy trình sau khi đăng bài thành công

Ngay sau khi đăng bài thành công lên Binance Square:
1. Di chuyển file nháp từ `queue/pending/<tên_file>.md` sang `queue/published/<tên_file>.md`.
2. Ghi bổ sung thông tin xuất bản vào cuối file đã di chuyển theo định dạng rõ ràng:
   ```markdown
   ---
   Published-At-UTC: <YYYY-MM-DDTHH:MM:SSZ>
   Post-ID: <post_id>
   Post-URL: <https://www.binance.com/...>
   ```
