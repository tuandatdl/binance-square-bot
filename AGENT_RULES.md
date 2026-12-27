# AGENT RULES — Binance Square Bot (HARD-LOCKED)

Mọi agent, trợ lý AI và tác vụ tự động hoá hoạt động trong repository `binance-square-bot` **BẮT BUỘC** tuân thủ tuyệt đối các quy tắc khóa cứng dưới đây. Không được phép bỏ qua hoặc lách luật dưới bất kỳ hình thức nào.

---

## 0. Kiến trúc tự động hoá 3 tầng (Tách bạch trách nhiệm & khóa an toàn)

Hệ thống vận hành theo mô hình **3 tầng độc lập** để vừa đảm bảo tự động hoàn toàn, vừa không vượt quyền mạng hoặc vượt rào kiểm duyệt:
1. **Tầng 1 — GitHub Actions #1 (`.github/workflows/fetch-market-data.yml`)**: Chạy theo lịch (`06:50`, `13:50`, `19:50` giờ VN — sớm 40 phút) để thu thập dữ liệu giá/funding công khai vào `data/latest_market_data.json` và vẽ 3 ảnh biểu đồ Dark Mode (`data/chart_*.png`), sau đó push lên nhánh `main`.
2. **Tầng 2 — Antigravity Scheduled Tasks (`07:30`, `14:30`, `20:30` giờ VN — Offline Draft Only)**: Chạy hoàn toàn cục bộ trên repo, **KHÔNG** gọi API bên ngoài và **KHÔNG** tự đăng bài. Chỉ đọc `data/latest_market_data.json` (độ tươi ≤ 120 phút), soạn bản nháp đúng chuẩn văn phong & công thức `1 Major + 2 Altcoin`, ghép ảnh `.png`, kiểm duyệt lần 1 bằng `scripts/compliance_check.py` và push cặp `.md` + `.png` vào `queue/pending/` trên nhánh `main`.
3. **Tầng 3 — GitHub Actions #2 (`.github/workflows/auto-publish.yml`)**: Tự động kích hoạt khi có file `.md` mới được push vào `queue/pending/` trên `main` (hoặc chạy tay qua `workflow_dispatch`). Kiểm tra khóa trần an toàn (**tối đa 3 bài/ngày** theo giờ VN), xử lý tối đa **1 file mới nhất mỗi lượt**, chạy **kiểm duyệt lần 2** bằng `scripts/compliance_check.py`, gọi `post-image.mjs` (nếu có `.png` đi kèm) hoặc `post-text.mjs` bằng secret `BINANCE_SQUARE_OPENAPI_KEY`, rồi di chuyển `.md` + `.png` sang `queue/published/` kèm metadata và push lại lên `main` với `[skip ci]` để chặn vòng lặp vô hạn. Nếu gặp lỗi API hoặc thiếu secret, file được giữ nguyên trong `queue/pending/` để xử lý thủ công.

---

## 1. Cấm tự động đăng bài trong Antigravity Scheduled Tasks (Tầng 2 — Offline Only)

- Các tác vụ Tự động hoá của Antigravity (Scheduled Tasks / Cron / Automations) **TUYỆT ĐỐI KHÔNG** được gọi skill `square-post`, không được chạy bất kỳ lệnh `post-*.mjs` nào, và không được gọi trực tiếp bất kỳ API đăng bài nào lên Binance Square.
- Mọi tác vụ định kỳ của Antigravity **chỉ được phép dừng lại** ở bước:
  1. **KHÔNG** gọi mạng bằng `scripts/fetch_market_data.py` trong Scheduled Task (dữ liệu công khai và 3 ảnh biểu đồ Dark Mode đã được GitHub Actions `.github/workflows/fetch-market-data.yml` cập nhật định kỳ vào `data/latest_market_data.json` và `data/chart_*.png`). Thay vào đó, đọc trực tiếp `data/latest_market_data.json` đã có sẵn trong repo và kiểm tra trường `timestamp_utc`: nếu file không tồn tại, lỗi định dạng/thiếu `timestamp_utc`, hoặc dữ liệu cũ hơn **120 phút** (2 giờ) so với thời điểm hiện tại, phải ghi log vào `logs/` và dừng ngay, tuyệt đối không bịa số liệu.
  2. Soạn bản nháp theo đúng chuẩn văn phong & minh bạch nguồn ở Mục 2 dựa trên `data/latest_market_data.json`, lưu vào `queue/pending/YYYY-MM-DD_HHMM_<slot>.md`, đồng thời sao chép ảnh biểu đồ tương ứng sang `queue/pending/YYYY-MM-DD_HHMM_<slot>.png`:
     - Khung `07:30`: `data/chart_daily_close.png` → `queue/pending/YYYY-MM-DD_0730_daily_close.png`
     - Khung `14:30`: `data/chart_futures_pulse.png` → `queue/pending/YYYY-MM-DD_1430_futures_pulse.png`
     - Khung `20:30`: `data/chart_us_watchlist.png` → `queue/pending/YYYY-MM-DD_2030_us_session_watchlist.png`
  3. Kiểm duyệt lần 1 bằng `python3 scripts/compliance_check.py <đường_dẫn_file_md>` cho đến khi đạt `RESULT: PASS`.
  4. Đồng bộ cả file nháp `.md` lẫn ảnh `.png` trong hàng đợi lên repo Private bằng lệnh:
     ```bash
     git add queue/pending/ && git commit -m "draft: <tên_file>" && git push
     ```
     (Chỉ stage `queue/pending/`, không commit log hay file tạm; hành động push lên `main` sẽ tự kích hoạt Tầng 3 `.github/workflows/auto-publish.yml` kiểm duyệt lần 2 và xuất bản.)
  5. Dừng lại và báo cáo đường dẫn cả file `.md` lẫn `.png` trong `queue/pending/`.

## 2. Quy chuẩn văn phong trader tự nhiên (chống văn phong AI) & minh bạch nguồn dữ liệu

- **Văn phong khách quan, tự nhiên như trader thật**:
  - **Cấm** viết tiêu đề hoàn toàn bằng chữ in hoa (`ALL CAPS`).
  - **Tối đa 1 dấu chấm than (`!`)** trong toàn bộ bài viết.
  - **Cấm** giật tít kiểu `"BREAKING"`, `"URGENT"` hoặc ngôn từ kích động/lùa gà.
- **Quy tắc chống văn phong AI (bắt buộc)**:
  - **TUYỆT ĐỐI KHÔNG** dùng nhãn chuyên mục kèm dấu hai chấm ở đầu bài (cấm `Daily Close Recap:`, `US Session Watchlist:`, `Futures Pulse:` hay các nhãn khuôn mẫu tương tự).
  - **TUYỆT ĐỐI KHÔNG** mở thân bài bằng các câu dẫn rập khuôn kiểu `Key Binance Spot...`, `Here are the key levels...`, `Here is a breakdown...`.
  - **Làm tròn số tự nhiên theo cách trader viết**: ưu tiên `$49.3K` hoặc `$49,350` (thay vì `49,348.22 USDT`), `$728M` (thay vì `728.1M USDT Binance Spot volume`), `$60` hoặc `$59.9` (thay vì `59.93 USDT`). **Không lặp lại cụm `Binance Spot` hay `market perp funding` quá 1 lần trong toàn bài.**
  - **Công thức phân phối bắt buộc (`1 Major + 2 Altcoin đang nóng` — luôn đủ đúng 3 `$cashtag`)**:
    - Mọi bài nháp ở cả 3 khung giờ **BẮT BUỘC** có **đúng 3 `$cashtag` duy nhất** (trong đó ít nhất 1 thẻ là altcoin ngoài `$BTC/$ETH/$SOL/$BNB`, chuẩn nhất là đúng tỷ lệ **1 Major + 2 Altcoin**) để vừa giữ độ phủ tìm kiếm vừa tránh trôi feed vì chỉ nhắc toàn coin lớn.
    - Tập trung 1 câu chuyện / góc nhìn sắc nhất từ dữ liệu — chỉ đi sâu đúng 3 đồng coin này (1 Major làm nền bối cảnh + 2 Altcoin đang có sóng/funding lệch mạnh), không điểm danh dàn trải 5 coin. Nêu rõ ý nghĩa của con số (ví dụ: funding âm sâu khi giá ở vùng hỗ trợ cho thấy phe short đang đông dần) với giọng điệu trung lập, tuyệt đối không kêu gọi mua/bán.
  - **Độ dài linh hoạt 350–750 ký tự** để đọc lướt cực nhanh trên điện thoại.
  - **Câu kết mở tương tác tự nhiên (bắt buộc)**: kết bài bằng **1 dòng cuối gợi mở ý kiến ngắn gọn** như trader thật trao đổi với cộng đồng (ví dụ hỏi góc nhìn thực chiến về thanh khoản, vị thế hay phản ứng giá), **KHÔNG** lặp lại mẫu câu hỏi nhị phân máy móc kiểu `A or B first?` và **KHÔNG** dán cứng dòng `Data only, not financial advice.` ở mọi bài — có thể thêm gọn `NFA.` / `DYOR.` khi phù hợp.
- **Minh bạch nguồn dữ liệu nhưng không quảng bá sàn đối thủ**:
  - Số liệu giá và khối lượng lấy từ `spot_source` có thể ghi gọn là **Binance Spot** (tối đa 1 lần trong bài, không lặp lại máy móc ở mỗi dòng).
  - Số liệu Funding Rate / Open Interest lấy từ `futures_source` ngoài Binance gọi ngắn gọn, trung lập là **`market perp funding`** / **`perp OI`** (tối đa 1 lần cho cụm `market perp funding`) — tuyệt đối **không gọi nhầm là Binance Futures** và **không nhắc tên quảng bá sàn đối thủ** (áp dụng cho cả văn bản lẫn ảnh biểu đồ).
- **Phân tách 3 phong cách rõ ràng theo khung giờ (đều áp dụng công thức `1 Major + 2 Altcoin`)**:
  - **07:30 (Daily Close)**: Ghi chú ngắn kiểu trader mở máy đầu ngày — 2–3 đoạn văn ngắn gọn, **KHÔNG dùng gạch đầu dòng**, lấy **1 Major (`$BTC`/`$ETH`/`$SOL`)** làm nền bối cảnh sau khi đóng nến ngày kết hợp **2 Altcoin dẫn đầu từ `top_spot_movers`** (hoặc 1 altcoin spot mover + 1 altcoin funding lệch mạnh) (kèm ảnh `chart_daily_close.png`).
  - **14:30 (Anomaly Spotlight)**: Soi điểm bất thường trên thị trường phái sinh — lấy **1 Major (`$BTC`/`$ETH`/`$SOL`)** làm mốc chuẩn so sánh và xoáy sâu vào **2 Altcoin có độ lệch Funding Rate mạnh nhất từ `top_futures_funding`** để phân tích tâm lý đám đông đang nghiêng về phe nào (kèm ảnh `chart_futures_pulse.png`).
  - **20:30 (Pre-US Levels)**: 2 mốc giá / kịch bản quan sát ngắn gọn trước phiên Mỹ — tối đa 2–3 dòng ngắn, nhịp nhanh, trực diện như một tweet của trader thực chiến, kết hợp **1 Major (`$BTC`/`$ETH`/`$SOL`)** làm trụ thị trường + **2 Altcoin nổi bật từ `top_spot_movers`** (hoặc 1 altcoin spot mover + 1 altcoin funding lệch mạnh) (kèm ảnh `chart_us_watchlist.png`).

## 3. Điều kiện bắt buộc để đăng bài (`square-post`)

- **Trong phiên chat tương tác (Agent thủ công)**: chỉ được phép gọi skill `square-post` (hoặc script đăng bài tương ứng) khi và chỉ khi **người dùng chủ động nhắn lệnh xác nhận đích danh tên file nháp** (ví dụ: `queue/pending/2026-12-26_2030_us_session_watchlist.md`) trong khung chat trực tiếp.
- **Trong luồng tự động hoá (Tầng 3)**: chỉ được thực thi qua workflow `.github/workflows/auto-publish.yml` trên GitHub Actions sau khi thỏa khóa trần **tối đa 3 bài/ngày (UTC+7)** và vượt qua **kiểm duyệt lần 2** bằng `python3 scripts/compliance_check.py <file>`.
- Trước khi đăng ở mọi luồng, phải đảm bảo file nháp tồn tại trong `queue/pending/` và đạt `RESULT: PASS` từ `python3 scripts/compliance_check.py <file>`.
- **Cách đăng bài kèm ảnh**:
  - Nếu tồn tại file ảnh `.png` cùng tên gốc trong `queue/pending/` (ví dụ `queue/pending/YYYY-MM-DD_HHMM_<slot>.png`), đăng bài bằng lệnh:
    ```bash
    node .agents/skills/square-post/scripts/post-image.mjs --text "<nội_dung>" --images "<đường_dẫn_png>"
    ```
    (**KHÔNG** truyền tham số `--title`).
  - Nếu không có ảnh `.png` đi kèm, dùng `node .agents/skills/square-post/scripts/post-text.mjs --text "<nội_dung>"`.

## 4. Quy tắc bảo mật tuyệt đối (API Key & Secrets)

- Chỉ được đọc `BINANCE_SQUARE_OPENAPI_KEY` từ:
  - Biến môi trường `BINANCE_SQUARE_OPENAPI_KEY` (hoặc GitHub Actions Repository Secret `secrets.BINANCE_SQUARE_OPENAPI_KEY` trong Tầng 3), hoặc
  - File cấu hình cục bộ `~/.config/binance-square/openapi-key`.
- **KHÔNG BAO GIỜ** truyền API key qua tham số dòng lệnh (CLI flags/arguments).
- **KHÔNG BAO GIỜ** in ra màn hình, ghi vào file log (`logs/`), in ra log GitHub Actions, ghi vào bản nháp, hoặc commit/push API key lên Git.
- Không yêu cầu người dùng dán API key trực tiếp dưới dạng văn bản thuần khi không cần thiết.

## 5. Quy trình sau khi đăng bài thành công

Ngay sau khi đăng bài thành công lên Binance Square:
1. Di chuyển file nháp từ `queue/pending/<tên_file>.md` sang `queue/published/<tên_file>.md`; nếu có file ảnh cùng tên `queue/pending/<tên_file>.png`, di chuyển luôn sang `queue/published/<tên_file>.png`.
2. Ghi bổ sung thông tin xuất bản vào cuối file `.md` đã di chuyển theo định dạng rõ ràng:
   ```markdown
   ---
   Published-At-UTC: <YYYY-MM-DDTHH:MM:SSZ>
   Post-ID: <post_id>
   Post-URL: <https://www.binance.com/...>
   ```
3. Commit và push cả `queue/pending/` và `queue/published/` lên nhánh `main`.
