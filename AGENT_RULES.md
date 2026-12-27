# AGENT RULES — Binance Square Bot (HARD-LOCKED)

Mọi agent, trợ lý AI và tác vụ tự động hoá hoạt động trong repository `binance-square-bot` **BẮT BUỘC** tuân thủ tuyệt đối các quy tắc khóa cứng dưới đây. Không được phép bỏ qua hoặc lách luật dưới bất kỳ hình thức nào.

---

## 1. Cấm tự động đăng bài trong Scheduled Tasks (Tự động hoá định kỳ)

- Các tác vụ Tự động hoá (Scheduled Tasks / Cron / Automations) **TUYỆT ĐỐI KHÔNG** được gọi skill `square-post`, không được chạy bất kỳ lệnh `post-*.mjs` nào, và không được gọi trực tiếp bất kỳ API đăng bài nào lên Binance Square.
- Mọi tác vụ định kỳ **chỉ được phép dừng lại** ở bước:
  1. **KHÔNG** gọi mạng bằng `scripts/fetch_market_data.py` trong Scheduled Task (dữ liệu công khai đã được GitHub Actions `.github/workflows/fetch-market-data.yml` cập nhật định kỳ vào `data/latest_market_data.json`). Thay vào đó, đọc trực tiếp `data/latest_market_data.json` đã có sẵn trong repo và kiểm tra trường `timestamp_utc`: nếu file không tồn tại, lỗi định dạng/thiếu `timestamp_utc`, hoặc dữ liệu cũ hơn **90 phút** so với thời điểm hiện tại, phải ghi log vào `logs/` và dừng ngay, tuyệt đối không bịa số liệu.
  2. Soạn bản nháp theo đúng chuẩn văn phong & minh bạch nguồn ở Mục 2 dựa trên `data/latest_market_data.json` và lưu vào `queue/pending/`.
  3. Kiểm duyệt bản nháp bằng `python3 scripts/compliance_check.py <đường_dẫn_file>` cho đến khi đạt `RESULT: PASS`.
  4. Đồng bộ hàng đợi lên repo Private bằng lệnh:
     ```bash
     git add queue/pending/ && git commit -m "draft: <tên_file>" && git push
     ```
     (Chỉ stage `queue/pending/`, không commit log hay file tạm, để các khung giờ sau đối chiếu trùng lặp 12 giờ và người dùng dễ theo dõi.)
  5. Dừng lại và báo cáo đường dẫn file nháp trong `queue/pending/` để người dùng tự kiểm duyệt.

## 2. Quy chuẩn văn phong trader tự nhiên (chống văn phong AI) & minh bạch nguồn dữ liệu

- **Văn phong khách quan, tự nhiên như trader thật**:
  - **Cấm** viết tiêu đề hoàn toàn bằng chữ in hoa (`ALL CAPS`).
  - **Tối đa 1 dấu chấm than (`!`)** trong toàn bộ bài viết.
  - **Cấm** giật tít kiểu `"BREAKING"`, `"URGENT"` hoặc ngôn từ kích động/lùa gà.
- **Quy tắc chống văn phong AI (bắt buộc)**:
  - **TUYỆT ĐỐI KHÔNG** dùng nhãn chuyên mục kèm dấu hai chấm ở đầu bài (cấm `Daily Close Recap:`, `US Session Watchlist:`, `Futures Pulse:` hay các nhãn khuôn mẫu tương tự).
  - **TUYỆT ĐỐI KHÔNG** mở thân bài bằng các câu dẫn rập khuôn kiểu `Key Binance Spot...`, `Here are the key levels...`, `Here is a breakdown...`.
  - **Làm tròn số tự nhiên theo cách trader viết**: ưu tiên `$49.3K` hoặc `$49,350` (thay vì `49,348.22 USDT`), `$728M` (thay vì `728.1M USDT Binance Spot volume`), `$60` hoặc `$59.9` (thay vì `59.93 USDT`). **Không lặp lại cụm `Binance Spot` hay `market perp funding` quá 1 lần trong toàn bài.**
  - **Tập trung 1 câu chuyện / góc nhìn sắc nhất từ dữ liệu**: chỉ nhắc 2–3 coin thực sự liên quan thay vì điểm danh đều cả 5 coin. Nêu rõ ý nghĩa của con số (ví dụ: funding âm sâu khi giá ở vùng hỗ trợ cho thấy phe short đang đông dần) với giọng điệu trung lập, tuyệt đối không kêu gọi mua/bán.
  - **Độ dài linh hoạt 350–750 ký tự** để đọc lướt cực nhanh trên điện thoại.
  - **Đa dạng hóa câu kết**: không lặp lại mãi câu hỏi nhị phân kiểu `A or B first?` và không dán cứng dòng `Data only, not financial advice.` ở mọi bài — có thể kết tự nhiên bằng 1 câu quan sát ngắn, một góc nhìn mở tự nhiên, hoặc thêm gọn `NFA.` / `DYOR.` khi cần.
- **Minh bạch nguồn dữ liệu nhưng không quảng bá sàn đối thủ**:
  - Số liệu giá và khối lượng lấy từ `spot_source` có thể ghi gọn là **Binance Spot** (tối đa 1 lần trong bài, không lặp lại máy móc ở mỗi dòng).
  - Số liệu Funding Rate / Open Interest lấy từ `futures_source` ngoài Binance gọi ngắn gọn, trung lập là **`market perp funding`** / **`perp OI`** (tối đa 1 lần cho cụm `market perp funding`) — tuyệt đối **không gọi nhầm là Binance Futures** và **không nhắc tên quảng bá sàn đối thủ**.
- **Phân tách 3 phong cách rõ ràng theo khung giờ**:
  - **07:30 (Daily Close)**: Ghi chú ngắn kiểu trader mở máy đầu ngày — 2–3 đoạn văn ngắn gọn, **KHÔNG dùng gạch đầu dòng**, đi thẳng vào biến động đáng chú ý nhất sau khi đóng nến ngày.
  - **14:30 (Anomaly Spotlight)**: Soi điểm bất thường trên thị trường phái sinh — chỉ chọn đúng 1–2 đồng coin có Funding Rate lệch cực đoan nhất hoặc đi ngược thị trường để phân tích tâm lý đám đông đang nghiêng về phe nào.
  - **20:30 (Pre-US Levels)**: 2 mốc giá / kịch bản quan sát ngắn gọn trước phiên Mỹ — tối đa 2–3 dòng ngắn, nhịp nhanh, trực diện như một tweet của trader thực chiến.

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
