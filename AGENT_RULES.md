# AGENT RULES — Binance Square Bot (HARD-LOCKED)

Mọi agent, trợ lý AI và tác vụ tự động hoá hoạt động trong repository `binance-square-bot` **BẮT BUỘC** tuân thủ tuyệt đối các quy tắc khóa cứng dưới đây. Không được phép bỏ qua hoặc lách luật dưới bất kỳ hình thức nào.

---

## 0. Kiến trúc tự động hoá 3 tầng (Tách bạch trách nhiệm & khóa an toàn)

Hệ thống vận hành theo mô hình **3 tầng độc lập** để vừa đảm bảo tự động hoàn toàn, vừa không vượt quyền mạng hoặc vượt rào kiểm duyệt:
1. **Tầng 1 — GitHub Actions #1 (`.github/workflows/fetch-market-data.yml`)**: Chạy theo lịch (`06:17/06:43`, `13:17/13:43`, `19:17/19:43` giờ VN — 2 lịch phút lẻ dự phòng) để thu thập dữ liệu giá/funding công khai vào `data/latest_market_data.json` và xuất 3 ảnh biểu đồ **Minimal Swiss Card** 2x Retina (`data/chart_*.png`), sau đó push lên nhánh `main`.
2. **Tầng 2 — Antigravity Scheduled Tasks (`07:30`, `14:30`, `20:30` giờ VN — Offline Draft Only)**: Chạy hoàn toàn cục bộ trên repo, **KHÔNG** gọi API bên ngoài và **KHÔNG** tự đăng bài. Luôn chạy `git pull --rebase origin main` trước khi đọc `data/latest_market_data.json` (độ tươi ≤ 120 phút), soạn bản nháp đúng chuẩn văn phong Discover & công thức `1 Major + 2 Altcoin`, ghép ảnh `.png`, kiểm duyệt lần 1 bằng `scripts/compliance_check.py` và push cặp `.md` + `.png` vào `queue/pending/` trên nhánh `main` bằng `bash scripts/push_pending.sh`.
3. **Tầng 3 — GitHub Actions #2 (`.github/workflows/auto-publish.yml`)**: Tự động kích hoạt khi có file `.md` mới được push vào `queue/pending/` trên `main` (hoặc chạy tay qua `workflow_dispatch`). Kiểm tra khóa trần an toàn (**tối đa 3 bài/ngày** theo giờ VN), xử lý tối đa **1 file mới nhất mỗi lượt**, chạy **kiểm duyệt lần 2** bằng `scripts/compliance_check.py`, gọi `post-image.mjs` (nếu có `.png` đi kèm) hoặc `post-text.mjs` bằng secret `BINANCE_SQUARE_OPENAPI_KEY`, rồi di chuyển `.md` + `.png` sang `queue/published/` kèm metadata và push lại lên `main` với `[skip ci]` để chặn vòng lặp vô hạn. Nếu gặp lỗi API hoặc thiếu secret, file được giữ nguyên trong `queue/pending/` để xử lý thủ công.

---

## 1. Cấm tự động đăng bài trong Antigravity Scheduled Tasks (Tầng 2 — Offline Only)

- Các tác vụ Tự động hoá của Antigravity (Scheduled Tasks / Cron / Automations) **TUYỆT ĐỐI KHÔNG** được gọi skill `square-post`, không được chạy bất kỳ lệnh `post-*.mjs` nào, và không được gọi trực tiếp bất kỳ API đăng bài nào lên Binance Square.
- Mọi tác vụ định kỳ của Antigravity **chỉ được phép dừng lại** ở bước:
  1. **Đồng bộ nhánh `main` trước khi đọc snapshot**: Chạy `git pull --rebase origin main` làm thao tác **ĐẦU TIÊN** trước khi đọc `data/latest_market_data.json` để không bao giờ đọc nhầm snapshot cũ trên VM. **KHÔNG** gọi mạng bằng `scripts/fetch_market_data.py` trong Scheduled Task (dữ liệu công khai và 3 ảnh biểu đồ Minimal Swiss Card đã được GitHub Actions `.github/workflows/fetch-market-data.yml` cập nhật định kỳ vào `data/latest_market_data.json` và `data/chart_*.png`). Sau khi pull, đọc trực tiếp `data/latest_market_data.json` đã có sẵn trong repo và kiểm tra trường `timestamp_utc`: nếu file không tồn tại, lỗi định dạng/thiếu `timestamp_utc`, hoặc dữ liệu cũ hơn **120 phút** (2 giờ) so với thời điểm hiện tại, phải ghi log vào `logs/` và dừng ngay, tuyệt đối không bịa số liệu.
  2. Soạn bản nháp theo đúng chuẩn văn phong & minh bạch nguồn ở Mục 2 dựa trên `data/latest_market_data.json`, lưu vào `queue/pending/YYYY-MM-DD_HHMM_<slot>.md`, đồng thời sao chép ảnh biểu đồ tương ứng sang `queue/pending/YYYY-MM-DD_HHMM_<slot>.png`:
     - Khung `07:30`: `data/chart_daily_close.png` → `queue/pending/YYYY-MM-DD_0730_daily_close.png`
     - Khung `14:30`: `data/chart_futures_pulse.png` → `queue/pending/YYYY-MM-DD_1430_futures_pulse.png`
     - Khung `20:30`: `data/chart_us_watchlist.png` → `queue/pending/YYYY-MM-DD_2030_us_session_watchlist.png`
  3. Kiểm duyệt lần 1 bằng `python3 scripts/compliance_check.py <đường_dẫn_file_md>` cho đến khi đạt `RESULT: PASS`.
  4. Đồng bộ cả file nháp `.md` lẫn ảnh `.png` trong hàng đợi lên repo Private bằng lệnh:
     ```bash
     git add queue/pending/ && git commit -m "draft: <tên_file>" && bash scripts/push_pending.sh
     ```
     (Chỉ stage `queue/pending/`, không commit log hay file tạm; hành động push lên `main` sẽ tự kích hoạt Tầng 3 `.github/workflows/auto-publish.yml` kiểm duyệt lần 2 và xuất bản.)
  5. Dừng lại và báo cáo đường dẫn cả file `.md` lẫn `.png` trong `queue/pending/`.

## 2. Quy chuẩn viết bài Binance Square Discover (chống văn phong AI) & minh bạch nguồn dữ liệu

- **Cấu trúc 3 phần chuẩn Discover (bắt buộc cho cả 3 khung giờ)**:
  1. **Dòng 1 — Scroll-stopping Hook (tối đa 1–2 câu ngắn)**:
     - Đặt `$cashtag` chính ngay trong **8 từ đầu tiên**.
     - Nêu thẳng **điểm tương phản hoặc bất thường** sắc nhất từ dữ liệu (ví dụ: `$BTC` đứng yên nhưng 2 altcoin hút thanh khoản mạnh, hoặc `market perp funding` âm sâu bất thường so với `$BTC`).
     - **TUYỆT ĐỐI KHÔNG** mở bài kiểu bản tin khô như `"$BTC closed the daily session flat around..."` hay tường thuật lại giá đóng cửa một cách đều đều.
     - **KHÔNG lặp lại cùng 1 mẫu câu mở đầu** giữa các bài gần nhau (như cấu trúc `yet ... ripped`); phải biến hóa cấu trúc hook tự nhiên theo từng phiên.
  2. **Phần thân — Ngắn gọn, dễ lướt trên mobile (tối đa 2–3 đoạn siêu ngắn, tổng bài ~450–900 ký tự)**:
     - **Không đọc lại toàn bộ bảng số liệu** (mọi số liệu chi tiết đã hiển thị trên ảnh Minimal Swiss Card). Chỉ chọn **2–3 con số đắt nhất** để làm sắc câu chuyện.
     - Bắt buộc có **1 câu giải mã cơ chế/dòng tiền khách quan** (ví dụ: thanh khoản spot đang xoay vòng sang mid-cap khi trụ lớn đi ngang, hay vị thế short đang bị nén chặt trên nhóm perp vốn hóa nhỏ) — giọng điệu trung lập, tuyệt đối không kêu gọi mua/bán.
  3. **Dòng cuối — Câu hỏi A/B kích bình luận + `NFA`**:
     - Kết bài bằng **1 câu hỏi đối lập 2 vế (A/B) thật ngắn** gắn đúng mã `$cashtag` trong bài để người đọc dễ chọn phe trong 3 giây (ví dụ: `"Real spot rotation into $HOME, or just thin-liquidity noise while $BTC sits under $50K?"`).
     - **Không** dùng cấu trúc câu lặp máy móc giống nhau giữa các bài (thay đổi góc đối lập bám sát dữ liệu từng phiên), **không** kêu gọi mua/bán, và kết thúc gọn với `NFA`.
- **Văn phong khách quan, tự nhiên như trader thật**:
  - **Cấm** viết tiêu đề hoàn toàn bằng chữ in hoa (`ALL CAPS`).
  - **Tối đa 1 dấu chấm than (`!`)** trong toàn bộ bài viết.
  - **Cấm** giật tít kiểu `"BREAKING"`, `"URGENT"` hoặc ngôn từ kích động/lùa gà.
- **Quy tắc chống văn phong AI (bắt buộc)**:
  - **TUYỆT ĐỐI KHÔNG** dùng nhãn chuyên mục kèm dấu hai chấm ở đầu bài (cấm `Daily Close Recap:`, `US Session Watchlist:`, `Futures Pulse:` hay các nhãn khuôn mẫu tương tự).
  - **TUYỆT ĐỐI KHÔNG** mở thân bài bằng các câu dẫn rập khuôn kiểu `Key Binance Spot...`, `Here are the key levels...`, `Here is a breakdown...`, hoặc câu tường thuật khô như `$BTC closed the daily session flat around...`.
  - **Làm tròn số tự nhiên theo cách trader viết**: ưu tiên `$49.2K` hoặc `$49,200` (thay vì `49,174.22 USDT`), `$784M` (thay vì `784.1M USDT Binance Spot volume`), `$60` hoặc `$59.8` (thay vì `59.81 USDT`). Với coin giá nhỏ, giữ số thập phân gọn dễ đọc (như `$0.0093`, `$0.00466`). **Không lặp lại cụm `Binance Spot` hay `market perp funding` quá 1 lần trong toàn bài.**
  - **Công thức phân phối bắt buộc (`1 Major + 2 Altcoin đang nóng` — luôn đủ đúng 3 `$cashtag`)**:
    - Mọi bài nháp ở cả 3 khung giờ **BẮT BUỘC** có **đúng 3 `$cashtag` duy nhất** theo tỷ lệ **1 Major (`$BTC`/`$ETH`/`$SOL`/`$BNB`) + 2 Altcoin** (trong đó ít nhất 1 thẻ là altcoin ngoài nhóm Major) để tối ưu độ phủ Discover và tránh trôi feed.
    - Tập trung vào 1 câu chuyện / điểm tương phản sắc nhất xoay quanh đúng 3 đồng coin này, không điểm danh dàn trải 5 coin. Không trùng bộ 3 `$cashtag` với bất kỳ bài nào trong `queue/pending/` hoặc `queue/published/` trong 12 giờ gần nhất.
    - **Quy tắc chống lặp altcoin & mẫu câu mở đầu**: Không chọn lại cùng 1 mã altcoin làm tâm điểm ở 2 bài liên tiếp trong vòng 24 giờ (trừ khi toàn thị trường không có mã khác `>$10M` vol), và không lặp lại cùng 1 mẫu câu mở đầu (như `yet ... ripped`) giữa các bài gần nhau.
- **Minh bạch nguồn dữ liệu nhưng không quảng bá sàn đối thủ**:
  - Số liệu giá và khối lượng lấy từ `spot_source` có thể ghi gọn là **Binance Spot** (tối đa 1 lần trong bài, không lặp lại máy móc ở mỗi dòng).
  - Số liệu Funding Rate / Open Interest lấy từ `futures_source` ngoài Binance gọi ngắn gọn, trung lập là **`market perp funding`** / **`perp OI`** (tối đa 1 lần cho cụm `market perp funding`) — tuyệt đối **không gọi nhầm là Binance Futures** và **không nhắc tên quảng bá sàn đối thủ** (áp dụng cho cả văn bản lẫn ảnh biểu đồ).
- **Phân tách 3 góc nhìn rõ ràng theo khung giờ (đều áp dụng cấu trúc Discover + công thức `1 Major + 2 Altcoin`)**:
  - **07:30 (Daily Close)**: Hook nêu ngay sự tương phản giữa **1 Major (`$BTC`/`$ETH`/`$SOL`)** đi ngang/giữ mốc sau đóng nến ngày với **2 Altcoin hút thanh khoản nhất từ `top_spot_movers`** (hoặc 1 altcoin spot mover + 1 altcoin funding lệch mạnh); 2–3 đoạn siêu ngắn **KHÔNG gạch đầu dòng**, 2–3 con số đắt nhất + 1 câu đọc dòng tiền xoay vòng + câu hỏi A/B ngắn kết bằng `NFA` (kèm ảnh `chart_daily_close.png`).
  - **14:30 (Futures Pulse — Derivatives Anomaly)**: Hook mở ngay bằng độ lệch `market perp funding` cực đoan của **2 Altcoin từ `top_futures_funding`** đặt cạnh sự bình lặng của **1 Major (`$BTC`/`$ETH`/`$SOL`)**; 2–3 đoạn siêu ngắn với 2–3 con số funding/OI đắt nhất + 1 câu giải mã trạng thái nén vị thế short/long khách quan + câu hỏi A/B ngắn kết bằng `NFA` (kèm ảnh `chart_futures_pulse.png`).
  - **20:30 (US Session Watchlist)**: Hook sắc, nhịp nhanh đặt ngay điểm tương phản thanh khoản trước giờ mở phiên Mỹ giữa **1 Major (`$BTC`/`$ETH`/`$SOL`)** và **2 Altcoin thanh khoản cao từ `top_spot_movers`** (hoặc 1 altcoin spot thanh khoản cao + 1 altcoin funding lệch mạnh); 2–3 đoạn siêu ngắn chọn lọc 2–3 mốc giá/vol đắt nhất + 1 câu đọc cơ chế thanh khoản trước phiên Mỹ + câu hỏi A/B ngắn kết bằng `NFA` (kèm ảnh `chart_us_watchlist.png`).
- **Tích hợp Orderflow, On-chain, Options & Prediction Markets cho 3 khung giờ cố định (`07:30`, `14:30`, `20:30`)**:
  - Ưu tiên lồng ghép tự nhiên **1 chỉ báo** có sẵn trong `data/latest_market_data.json` (như `Taker Buy %`, `Vol Spike`, `OI Delta`, `Stablecoin 7d flow`, `Fear & Greed`, hoặc `BTC DVOL`, `Options Max Pain`, `Put/Call OI`, `prediction-market odds` trong `macro_onchain`) khi giá trị khác `None` để tăng chiều sâu phân tích dòng tiền.
  - **Minh bạch nhưng trung lập, cấm nhắc tên nền tảng bên thứ ba**: Luôn gọi trung lập là **`"options positioning"`** / **`"options market"`** và **`"prediction markets"`** — tuyệt đối **không** viết tên nền tảng bên thứ ba (cấm `"Deribit"`, `"Polymarket"`, `"Hyperliquid"`, v.v.), không bịa/ép về `0%` khi trường dữ liệu là `None`, và vẫn phải vượt qua `python3 scripts/compliance_check.py`.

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
