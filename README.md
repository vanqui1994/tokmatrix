# TokMatrix AI Studio v3.8 (SSMATool TikTok)

Nền tảng tất-cả-trong-một phục vụ **quản lý đội kênh TikTok đa quốc gia**, **sản xuất video tự động bằng AI & 2D/3D Engine**, **tối ưu thuật toán FYP / Bật Kiếm Tiền (BKT)** và **đăng tải tự động qua WireGuard VPN riêng cho từng kênh**.

---

## Mục lục

1. [Cài đặt & Khởi chạy nhanh](#1-cài-đặt--khởi-chạy-nhanh)
2. [Chi tiết từng chức năng theo phân hệ](#2-chi-tiết-từng-chức-năng-theo-phân-hệ)
   - [I. Phân hệ Tổng quan (`Overview`)](#i-phân-hệ-tổng-quan-overview)
   - [II. Phân hệ Tài khoản & Kênh (`Accounts`)](#ii-phân-hệ-tài-khoản--kênh-accounts)
   - [III. Phân hệ Sản xuất Video (`Production`)](#iii-phân-hệ-sản-xuất-video-production)
   - [IV. Phân hệ Tài nguyên AI (`Resources`)](#iv-phân-hệ-tài-nguyên-ai-resources)
   - [V. Phân hệ Đăng & Tự động hoá (`Publish`)](#v-phân-hệ-đăng--tự-động-hoá-publish)
   - [VI. Phân hệ Hệ thống (`System`)](#vi-phân-hệ-hệ-thống-system)
3. [Cơ chế Bảo vệ Kênh & Chống Vi phạm Thuật toán](#3-cơ-chế-bảo-vệ-kênh--chống-vi-phạm-thuật-toán)
4. [Bảo mật, Sao lưu & Vận hành VPS](#4-bảo-mật-sao-lưu--vận-hành-vps)
5. [Kiểm thử (Testing)](#5-kiểm-thử-testing)

---

## 1. Cài đặt & Khởi chạy nhanh

### Yêu cầu hệ thống
- **Python 3.9+** (khuyến nghị Python 3.10+)
- **Node.js 18+** (phục vụ kiểm tra cú pháp JS và công cụ render phụ trợ)
- **FFmpeg & FFprobe** (bắt buộc cho xử lý video, chuẩn hóa âm thanh, lách mã băm MP4)
- **Playwright Chromium / Google Chrome** (phục vụ đăng video qua TikTok Studio, quét dữ liệu kênh và render hoạt hình 2D/3D)
- **wireproxy** (cầu nối WireGuard tạo SOCKS5 proxy cục bộ theo từng kênh mà không cần quyền `root`)

### Các bước cài đặt

```bash
# 1. Tạo và kích hoạt môi trường ảo
python3 -m venv .venv
source .venv/bin/activate

# 2. Cài đặt thư viện Python
pip install -r bkt_web/requirements.txt

# 3. Cài đặt trình duyệt Chromium cho Playwright
playwright install chromium

# 4. Khởi tạo cấu hình môi trường
cp .env.example .env
```

### Khởi chạy ứng dụng Web Admin

```bash
python3 -m bkt_web.server
```

- Giao diện quản trị (**AdminLTE 4 SPA**): `http://localhost:8080`
- Tài khoản mặc định lần đầu khởi tạo lấy từ biến môi trường `ADMIN_INIT_PASSWORD` (hoặc tự sinh ngẫu nhiên và in ra màn hình console).

---

## 2. Chi tiết từng chức năng theo phân hệ

Giao diện quản trị tại `bkt_web/static/admin/` được chia thành **6 phân hệ chính** với **19 trang chức năng chuyên biệt**:

---

### I. Phân hệ Tổng quan (`Overview`)

#### 1. Bảng điều khiển (`#/dashboard` — `bkt_web/static/admin/js/pages/dashboard.js`)
Trung tâm chỉ huy toàn bộ hệ thống theo thời gian thực:
- **12 chỉ số KPI cốt lõi**: Tổng số kênh, số kênh đã BKT / chưa BKT / DIE, tổng người theo dõi, tổng lượt xem, số kênh đang bật VPN, tiến độ đăng video trong ngày và tỉ lệ thành công.
- **Biểu đồ đa chế độ**:
  - *Khán giả*: Biểu đồ tăng trưởng Follower và Views toàn hệ thống.
  - *Doanh thu*: Biểu đồ doanh thu ước tính phân tách theo từng đơn vị tiền tệ.
  - *Sức khỏe kênh*: Phân bố điểm sức khỏe kênh và trạng thái hoạt động.
- **Giám sát Nhà máy Autopilot & Kênh đang ngâm VPN**: Hiển thị danh sách các kênh đang trong thời gian nghỉ/ngâm IP (`rest_until`) và trạng thái các dây chuyền sản xuất tự động.

#### 2. Thống kê tài khoản (`#/stats` — `bkt_web/static/admin/js/pages/stats.js`)
Báo cáo phân tích chuyên sâu từ lịch sử chụp chỉ số kênh (`account_stats_history` & `routes/stats_routes.py`):
- **Tăng trưởng Follower theo ngày**: Lấy mốc bản chụp cuối cùng mỗi ngày (`MAX(captured_ts)`) của từng kênh rồi cộng gộp, có chọn khoảng ngày (`7 / 14 / 30 / 90` ngày) và lọc theo nhóm kênh hoặc trạng thái.
- **Phân bổ đội kênh**: Biểu đồ tròn & cột thống kê kênh theo trạng thái (`LIVE`, `DIE`, `WARN`), theo thị trường quốc gia (`JP`, `KR`, `DE`, `US`, `VN`...) và tình trạng gắn VPN.
- **Doanh thu đa tiền tệ minh bạch**: Doanh thu từ `income_details` được nhóm riêng theo từng đơn vị tiền tệ (`USD`, `JPY`, `KRW`, `EUR`, `VND`), **tuyệt đối không cộng gộp ngang hàng các ngoại tệ khác nhau**.
- **Xếp hạng Kênh & Video hiệu suất cao**: Bảng tổng hợp các kênh tăng trưởng nhanh nhất và các video có tỉ lệ chuyển đổi cao nhất.

---

### II. Phân hệ Tài khoản & Kênh (`Accounts`)

#### 3. Kênh TikTok (`#/channels` — `bkt_web/static/admin/js/pages/channels.js`)
Trạm quản lý toàn diện vòng đời của từng kênh TikTok:

- **Quản lý danh sách & phân loại thông minh**:
  - Chia tab trực quan: *Tất cả kênh*, *Kênh đã BKT*, *Kênh chưa BKT (đang nuôi)*, *Kênh DIE*, và *Gợi ý kênh cần xử lý*.
  - Hỗ trợ tìm kiếm nhanh, lọc theo nhóm kênh (`group_name`), quốc gia, trạng thái cookie và VPN.
- **Chấm điểm Sức Khỏe Kênh (0–100 điểm)**:
  - Tự động tính điểm dựa trên 4 trụ cột: trạng thái sống của kênh, độ tươi của dữ liệu quét, tương tác trung bình trên 20 video gần nhất và trạng thái gắn VPN riêng.
- **Theo dõi Tiến độ BKT & Chuỗi ngày đăng (Streak)**:
  - Thanh tiến độ trực quan hướng tới mốc **10.000 Followers** và **100.000 Views trong 30 ngày** (điều kiện Creator Rewards Program).
  - Tự động đếm số ngày đăng bài liên tiếp (**Streak**) để duy trì độ tin cậy của kênh với thuật toán.
- **Định vị Ngách AI (`CategoryType` & `DiversificationId`) & Cảnh báo Lệch Ngách**:
  - Phân tích các video gần nhất để xác định **Ngách chính** của kênh và tỉ lệ đồng nhất chủ đề.
  - Tự động bật cờ cảnh báo **Lệch ngách** khi kênh đăng quá nhiều chủ đề phân tán khiến thuật toán không định danh được tệp khán giả.
- **Chẩn đoán Video theo Mã Nội Bộ TikTok (`bkt_web/tiktok_metadata.py`)**:
  - Đọc và giải mã trực tiếp `categoryType`, `diversificationId` và `penaltyContext` của từng video:
    - `QUALIFIED_NORMAL`: Video sạch, đủ chuẩn phân phối FYP.
    - `FLAG_REUP_SUPPRESSED` (`arb_content_safety_status = 301 / 302`): Cảnh báo trùng lặp nội dung / Reup, bị bóp tương tác.
    - `FLAG_AUDIO_COPYRIGHT` (`audio_copyright_check_CopyrightStatus = 200`): Vi phạm bản quyền âm thanh.
    - `FLAG_FYP_SHADOWBAN` (`not_recommend_status = 1`): Bị chặn đề xuất For You Page.
    - `NO_PENALTY_DATA`: Khi dữ liệu trả về thiếu trường kiểm duyệt, hệ thống ghi nhận rõ là chưa đủ dữ liệu thay vì báo "sạch" giả.
- **Quét Video Chế Độ Khách (`bkt_web/tiktok_guest.py`) & Phân tích JSON / View-Source**:
  - Quét danh sách video công khai của kênh như người xem thông thường (không dùng cookie kênh, không đánh thức phiên đăng nhập; nếu bị TikTok giới hạn tạm thời sẽ tự động đi qua WireGuard VPN riêng của kênh đó).
  - Nút **"Phân tích JSON / view-source"** cho phép dán trực tiếp JSON `item_list` hoặc mã nguồn HTML trang TikTok để giải mã ngay các cờ ẩn mà không cần ghi vào cơ sở dữ liệu.
- **Dữ liệu TikTok Studio Xác Minh Chỉ Đọc (`bkt_web/tiktok_verified.py`)**:
  - Truy xuất trực tiếp qua cookie mã hóa và đường hầm WireGuard riêng của kênh (`GET /api/channels/{id}/tiktok-data`) với múi giờ tự động khớp theo quốc gia của kênh (`timezone_for`):
    - **Analytics**: Tổng quan lượt xem, lượt thích, bình luận, chia sẻ, nguồn lưu lượng (For You, Follow, Search) và nhân khẩu học khán giả.
    - **Video Insights**: Thời lượng xem trung bình, tỉ lệ xem hết video và biểu đồ giữ chân người xem.
    - **Rewards, Programs & Wallet**: Doanh thu Creator Rewards và số dư ví (ẩn thông tin định danh rút tiền nhạy cảm).
- **Kiểm tra Video Chuyên Sâu & Xóa Video Vi Phạm (`bkt_web/tiktok_video_checks.py`, `bkt_web/tiktok_video_ops.py`)**:
  - Kiểm tra riêng biệt trạng thái lập chỉ mục tìm kiếm (`indexEnabled`) và chi tiết án phạt Studio (`getPenaltyDetails`).
  - **So trùng ảnh bìa (Cover dHash)**: So sánh tối đa 60 ảnh bìa trong cùng một kênh để phát hiện sớm các video có thumbnail quá giống nhau.
  - **Xóa video an toàn**: Chỉ thực thi xóa khi có xác nhận `confirm: true` và phản hồi `status_code=0` từ TikTok qua phiên quét an toàn.
- **Đổi Username (`uniqueId`) & Đổi Avatar chuẩn ấm kênh (`bkt_web/tiktok_profile_ops.py`)**:
  - Kiểm tra tính hợp lệ của Username mới (chữ thường, số, `_`, `.`, 2–24 ký tự) và cảnh báo khóa 30 ngày của TikTok trước khi đổi.
  - Tự động cắt ảnh đại diện vuông chuẩn `720x720` và đẩy lên TikTok thông qua đúng VPN + Chrome Profile của kênh.
  - **Luật bảo vệ kênh**: Bắt buộc kênh đã ngâm VPN tối thiểu 24h mới cho phép đổi hồ sơ, và sau khi đổi sẽ **khóa đổi VPN trong 24h tiếp theo (`vpn_swap_blocked_until`)** để tránh dính cờ bất thường bảo mật.

#### 4. Chrome Profile Kênh (`#/profiles` — `bkt_web/static/admin/js/pages/profiles.js`, `bkt_web/profile_session.py`)
Quản lý môi trường trình duyệt cô lập cho từng kênh:
- Mỗi kênh sở hữu một thư mục Chrome Profile riêng biệt (`bkt_web/profiles/channel_<id>`) cùng thông số phần cứng/trình duyệt cố định (`device_for`: User-Agent, độ phân giải, múi giờ, ngôn ngữ khớp với quốc gia VPN).
- **Mở trình duyệt đăng nhập tay (`open-login`)**: Khởi chạy Chrome đi kèm cổng VPN của kênh trên màn hình ảo (noVNC) để người vận hành quét QR / giải Captcha, tuyệt đối không tự động tắt ngang trình duyệt đang mở tay.
- **Lưu phiên (`save-session`)**: Trích xuất và mã hóa lại toàn bộ Cookie + Storage sau khi đăng nhập thành công.
- **Sao lưu, Khôi phục & Dọn rác định kỳ**: Nén sao lưu profile quan trọng và tự động dọn bộ nhớ đệm (`Cache`, `Code Cache`, `Service Worker`) giúp tiết kiệm dung lượng ổ cứng VPS.

#### 5. Mạng & WireGuard VPN (`#/network` — `bkt_web/static/admin/js/pages/network.js`, `bkt_web/vpn_manager.py`, `bkt_web/vpn_bridge.py`)
Hệ thống định tuyến IP độc lập cho từng kênh:
- **Kho cấu hình WireGuard (`.conf`)**: Nhập hàng loạt file cấu hình VPN, tự động phân tích Endpoint, IP nội bộ và quốc gia.
- **Chính sách 1 Kênh – 1 Server VPN độc lập**: Ngăn chặn việc gán trùng một máy chủ VPN cho nhiều kênh đang hoạt động cùng lúc.
- **Cầu nối `wireproxy` SOCKS5 không cần quyền Root**: Tự động dựng cổng SOCKS5 cục bộ cho từng kênh, kiểm tra IP thực tế (`https://api.ipify.org`) trước khi cho phép trình duyệt kết nối. Nếu VPN đứt kết nối, mọi tác vụ của kênh đó sẽ dừng ngay lập tức — **tuyệt đối không rò rỉ IP gốc của máy chủ**.

---

### III. Phân hệ Sản xuất Video (`Production`)

#### 6. Video Studio / Compare Studio (`#/studio` — `bkt_web/static/admin/js/pages/studio.js`, `bkt_web/compare_native.py`)
Xưởng dựng video so sánh, bảng xếp hạng và dữ liệu trực quan 2D/3D:
- Hỗ trợ các mẫu video triệu view: So sánh trụ 3D (Pillar Comparison), Tiến hóa theo dòng thời gian (Timeline Evolution), Đối đầu trực diện (VS Battle), Xếp hạng Top 10...
- Tích hợp trình chỉnh sửa kịch bản trực quan, tùy chỉnh camera, ánh sáng, hiệu ứng hạt, giọng đọc TTS đa ngôn ngữ và xuất video MP4 chuẩn 60 FPS.

#### 7. Matrix Log (`#/matrix-log` — `bkt_web/static/admin/js/pages/matrix_log.js`)
Màn hình Terminal giám sát dây chuyền sản xuất hàng loạt (Matrix SLL):
- Hiển thị log thời gian thực của các tiến trình dựng video hàng loạt, tiến độ render từng khung hình, ghép âm thanh FFmpeg và thông báo lỗi chi tiết.

#### 8. Story Remake (`#/story-remake` — `bkt_web/static/admin/js/pages/story_remake.js`)
Công cụ tái tạo nội dung từ video nguồn:
- Tải video mẫu từ TikTok/YouTube/Douyin, bóc tách lời thoại bằng `faster-whisper` (`bkt_web/services/speech.py`), phân tích cấu trúc cảnh bằng Gemini (`bkt_web/services/gemini.py`) và dựng lại thành video mới hoàn toàn bằng giọng đọc và hình ảnh riêng.

#### 9. Xưởng Remake 2D Native Vector (`#/remake` — `bkt_web/static/admin/js/pages/remake.js`, `bkt_web/remake_vector.py`)
Hệ thống dựng phim hoạt hình 2D Vector hoàn toàn bằng mã nguồn (`remake_vector_engine.js` & `remake_vector_catalog.json`):
- **Thư viện hơn 110 Rigs & Gói mở rộng (`remake_vector_packs/`)**:
  - Nông trại, cây ăn quả 4 mùa, giàn leo, rau củ, động vật 4 chân, chim chóc, côn trùng, sinh vật biển.
  - Nhân vật Chibi, gói Y khoa (`medical`) và Thế giới Cơ thể (`body_world`: 13 tế bào bảo vệ, 10 vi khuẩn/virus, 17 cơ quan nội tạng, 12 bối cảnh vi mô).
  - Trang phục (`outfits`), phương tiện giao thông (`vehicles`), công trình (`buildings`), đồ ăn (`foods`), tái chế & môi trường (`recycling`).
- **Render từng khung hình chính xác tuyệt đối (`window.renderFrame(seconds)`)**: Đảm bảo chuyển động mượt mà, khớp khẩu hình và hành động theo đúng mốc thời gian kịch bản.
- **Khóa kịch bản chuẩn xác (`remake_verified_scripts.json`)**: Lưu trữ kịch bản đã duyệt theo mã băm `SHA-256` của video gốc, giữ nguyên thời lượng từng cảnh và tuyến nhân vật.

#### 10. Muse Film, POV Studio & Dola (`#/muse`, `#/pov`, `#/dola`)
Các công cụ sáng tạo chuyên biệt:
- **Muse Film (`#/muse`)**: Dựng phim ngắn AI theo phân cảnh điện ảnh.
- **POV Studio (`#/pov`)**: Sản xuất dòng video góc nhìn thứ nhất (First-Person POV) gây tò mò cao.
- **Dola Assistant (`#/dola`)**: Trợ lý ý tưởng, chuyển đổi văn phong và tối ưu lời thoại đa ngôn ngữ.

---

### IV. Phân hệ Tài nguyên AI (`Resources`)

#### 11. Kho Ảnh AI (`#/ai-images` — `bkt_web/static/admin/js/pages/ai_images.js`)
Thư viện quản lý tập trung toàn bộ hình ảnh nhân vật, bối cảnh và đạo cụ đã sinh ra từ các mô hình AI, hỗ trợ tìm kiếm, gắn thẻ và tái sử dụng nhanh cho nhiều dự án video.

#### 12. Cầu Nối Antigravity IDE (`#/bridge` — `bkt_web/static/admin/js/pages/bridge.js`, `bkt_web/antigravity_agent.py`)
Cơ chế phối hợp sinh ảnh bất đồng bộ giữa TokMatrix và Antigravity IDE:
- Giao việc sinh ảnh qua hàng đợi tệp tin nguyên tử (`storage/antigravity_queue/inbox/` → `outbox/`).
- Hiển thị tiến độ từng yêu cầu sinh ảnh, xem trước kết quả và tự động ghép vào quy trình dựng video ngay khi ảnh hoàn tất.

#### 13. Tải & Chuẩn Hóa Media (`#/media` — `bkt_web/static/admin/js/pages/media.js`, `bkt_web/routes/media_routes.py`)
Công cụ thu thập và xử lý nguyên liệu đầu vào:
- Tải video chất lượng cao từ nhiều nền tảng, kiểm tra thông số kỹ thuật bằng FFprobe (độ phân giải, codec, bitrate, thời lượng thực) và chuẩn hóa về định dạng chuẩn TikTok (9:16, H.264/AAC).

---

### V. Phân hệ Đăng & Tự động hoá (`Publish`)

#### 14. Bắt Trend & Phóng Video (`#/creator` — `bkt_web/static/admin/js/pages/creator_toolkit.js`, `bkt_web/tiktok_creator_toolkit.py`)
Bộ công cụ chiến lược giúp nhà sáng tạo tối ưu thời gian sản xuất và đón đầu xu hướng theo từng thị trường (**Giao diện 3 Tab trực quan**):

- **Đồng hồ Giờ Vàng 5 Thị Trường (Đức, Hàn Quốc, Nhật Bản, Mỹ, Việt Nam)**:
  - Hiển thị trực tiếp giờ địa phương của từng quốc gia và đếm ngược tới khung giờ vàng tiếp theo.
  - **Chiến thuật hẹn giờ trước đỉnh sóng 20 phút**: Tự động tính mốc thời gian tối ưu để video vượt qua vòng kiểm duyệt máy học (`tns_status=102`, mất ~10–15 phút) và sẵn sàng phân phối đúng lúc lượng người dùng đạt đỉnh.
- **Tab 1 — Phóng Video & Đuổi Sóng**:
  - **Bệ Phóng Đa Kênh 1-Click (4 bước kèm Xem trước Điện thoại TikTok trực tiếp)**:
    1. *Chọn Video*: Chọn nhanh từ thư viện phân loại sẵn (**Tất cả / Đạt chuẩn BKT ≥60s / Shorts <60s**) kèm tìm kiếm tên file.
    2. *Chọn Kênh Nhận Bài*: Lọc nhanh theo quốc gia hoặc bấm **"Chỉ chọn kênh Đạt Chuẩn BKT"**, hiển thị rõ điểm sức khỏe, ngách của kênh và trạng thái VPN.
    3. *Caption, Hashtag & Biến thể Hook*: Nhập nhiều câu mở đầu (Hook) trên từng dòng để hệ thống tự động xoay vòng cho mỗi kênh, kèm nút chèn nhanh bộ Hashtag xu hướng theo quốc gia.
    4. *Lá chắn An toàn Thuật toán*:
       - **Đổi vân tay MP4 riêng cho từng kênh (`unique_per_channel`)**: Mỗi kênh nhận một bản MP4 có mã băm `SHA-256`, `creation_time` và khoảng cắt mili-giây cuối hoàn toàn khác nhau để chặn đứng cờ quét trùng lặp `arb_content_safety_status=301`.
       - **Hàng rào Khóa Ngách (Niche Guard)**: Tự động chặn nếu đăng nhầm video khác chủ đề vào kênh đã định hình ngách (trừ khi bật ghi đè có chủ đích).
       - **Bảo vệ RPM**: Mặc định tắt nhãn `aigc_label=0` cho video 2D/3D/so sánh để tránh bị giảm 40–70% đơn giá RPM.
  - **Radar Đuổi Sóng Phần 2 (Part 2 Booster)**: Tự động quét toàn bộ video đăng trong 72h qua để phát hiện các video đang có tốc độ tăng trưởng lượt xem cao (Velocity/h) hoặc nhiều bình luận, kèm nút **"Làm ngay Phần 2"** để nhân bản kịch bản ăn theo luồng đề xuất.
- **Tab 2 — Ý Tưởng, Kịch Bản 65s & Chấm Điểm FYP**:
  - **Kho Ý Tưởng Xu Hướng (Local Cache 6h)**: Lưu đệm cục bộ theo từng quốc gia & ngách nội dung, giúp tra cứu tức thì các mẫu câu Hook, từ khóa bình luận mồi (Comment Bait) và cấu trúc giữ chân mà không tốn chi phí gọi API lặp lại.
  - **Máy Tạo Kịch Bản 65 Giây Chuẩn BKT**: Sinh khung kịch bản 6 phân đoạn vàng (*0–3s Hook gây sốc → 3–15s Mở rộng → 15–30s Cao trào 1 → 30–45s Cú ngoặt giữ chân → 45–60s Giải mã giá trị → 60–65s Câu nối lặp vòng Seamless Loop*), kèm nút đẩy thẳng sang ô Caption của Bệ Phóng.
  - **Máy Chấm Điểm FYP Pre-Flight (Thang 100 điểm — Hạng S / A / B / C)**:
    - Tự động đọc thời lượng thực của file `.mp4` từ header nhị phân `mvhd` (không cần mở trình phát nặng).
    - Chấm điểm toàn diện: Thời lượng chuẩn BKT (`≥ 62s`), sức mạnh câu Hook 3 giây đầu, cấu trúc giữ chân người xem, câu hỏi kích thích bình luận, số lượng Hashtag vàng (3–5 thẻ) và khung giờ đăng.
    - Nút **"Tự tối ưu lên Hạng S"**: Tự động chuẩn hóa thời lượng thành 65s, bổ sung câu hỏi mồi bình luận theo đúng ngôn ngữ thị trường và cắt gọn bộ Hashtag về 4 thẻ chuẩn nhất.
- **Tab 3 — Trạm Sát Hạch BKT 30 Ngày**:
  - Kiểm toán toàn bộ đội kênh so với tiêu chuẩn **Creator Rewards Program** (10.000 Followers + 100.000 Views + Điểm sức khỏe ≥ 70 + Đã gắn VPN riêng) và đưa ra khuyến nghị hành động cụ thể cho từng kênh (*Đủ chuẩn bật BKT / Cần đẩy thêm Follow / Cần đẩy thêm View / Cần ngâm ấm kênh*).

#### 15. Lịch Đăng TikTok (`#/upload` — `bkt_web/static/admin/js/pages/upload.js`, `bkt_web/tiktok_publisher.py`)
Trình quản lý hàng đợi và thực thi đăng bài tự động lên TikTok Studio:
- **4 chế độ quản lý trực quan**: *Tạo lịch đăng mới*, *Hàng đợi theo kênh*, *Lịch tháng*, và *Danh sách theo ngày*.
- **Trình duyệt xuất bản thông minh (`tiktok_publisher.py`)**:
  - Tự động phát hiện và đóng các hộp thoại hướng dẫn/kiểm duyệt nội dung của TikTok Studio bằng ngôn ngữ bản địa của tài khoản (Nhật, Hàn, Đức, Anh, Việt...).
  - Bộ gõ Caption chuyên biệt (`_type_caption`): Chèn mượt các ký tự tượng hình CJK (Tiếng Nhật Kanji/Kana, Tiếng Hàn Hangul) bằng `keyboard.insert_text` kết hợp gõ từng phím cho chữ Latin và Hashtag, đảm bảo không bao giờ rơi chữ hoặc lệch nội dung.
  - Tự động xử lý trường hợp trang TikTok Studio tải chậm qua VPN hoặc render lại DOM giữa chừng mà không làm đứt tiến trình đính kèm file video.

#### 16. Autopilot (`#/autopilot` — `bkt_web/static/admin/js/pages/autopilot.js`)
Dây chuyền tự động hóa khép kín từ sản xuất đến xuất bản:
- Tự động lấy chủ đề từ hàng đợi → Sinh kịch bản → Dựng video → Chạy kiểm định chất lượng tự động (**QA Gate & DupGuard** kiểm tra khung hình đen, âm lượng câm, trùng lặp khung hình) → Tự động làm mới mã băm video và xếp lịch đăng vào khung giờ vàng của từng kênh.

---

### VI. Phân hệ Hệ thống (`System`)

#### 17. Sơ Đồ Luồng Live (`#/flow` — `bkt_web/static/admin/js/pages/flow.js`, `bkt_web/routes/flow_routes.py`)
Bản đồ trực quan kiểu **n8n** theo dõi trạng thái vận hành thời gian thực của 3 luồng cốt lõi:
1. **Luồng Autopilot**: Từ hàng đợi kịch bản → Render → Kiểm định QA → Đóng gói xuất bản.
2. **Luồng Đăng TikTok**: Từ hàng đợi lịch đăng → Bật VPN → Khởi chạy Chrome Profile → Tải lên Studio → Xác minh bài đăng.
3. **Luồng Script Queue**: Tiến độ xử lý các kịch bản sản xuất hàng loạt.

#### 18. Cài Đặt Hệ Thống & Kho Khoá API (`#/settings` — `bkt_web/static/admin/js/pages/settings.js`, `bkt_web/routes/system_routes.py`)
- **Kho Khóa API mã hóa (`api_keys`)**: Lưu trữ khóa Gemini (`ai.gemini`), OpenAI, ElevenLabs... bằng mã hóa đối xứng **Fernet**, kèm chức năng kiểm tra kết nối trực tiếp (`Test Key`) và chuỗi dự phòng tự động chuyển đổi model khi hết hạn mức (`bkt_web/services/gemini.py`).
- **Quản lý cấu hình hệ thống & Sao lưu Database**: Tùy chỉnh giới hạn luồng chạy, thời gian nghỉ giữa các lần đăng và tải bản sao lưu cơ sở dữ liệu.

#### 19. Worker Nền (`#/workers` — `bkt_web/static/admin/js/pages/workers.js`, `bkt_web/workers.py`)
Bảng giám sát tập trung toàn bộ các tiến trình chạy ngầm trong hệ thống:
- Theo dõi trạng thái sống (`alive`), chu kỳ chạy, lần hoạt động gần nhất và biến môi trường bật/tắt của từng worker (`upload-scheduler`, `needs-check-verifier`, `autopilot-daemon`, `vpn-idle-reaper`, `profile-janitor`...).

---

## 3. Cơ chế Bảo vệ Kênh & Chống Vi phạm Thuật toán

Hệ thống được thiết kế với các chốt chặn kỹ thuật nghiêm ngặt để bảo vệ tài khoản TikTok khi vận hành số lượng lớn:

1. **Chống đăng trùng bài tuyệt đối (`clicked_post_at` & `NEEDS_CHECK`)**:
   - Ngay khoảnh khắc trình duyệt bấm nút **Post / Đăng** trên TikTok Studio, hệ thống ghi nhận dấu thời gian `clicked_post_at` vào cơ sở dữ liệu.
   - Nếu mạng VPN chập chờn khiến trình duyệt không kịp đọc thông báo thành công sau khi đã bấm nút Đăng, tác vụ sẽ chuyển sang trạng thái **`NEEDS_CHECK`** (tuyệt đối không đánh dấu `FAILED` để thử đăng lại ngay gây trùng video trên kênh).
   - Luồng nền `needs-check-verifier` sẽ tự động kiểm tra lại trang hồ sơ của kênh sau vài phút: nếu video đã lên sóng sẽ tự chuyển sang `SUCCESS`; trên giao diện quản trị, mọi tác vụ đã có `clicked_post_at` đều khóa nút "Đăng lại".
2. **Làm mới Vân tay Video (`bkt_web/video_sanitizer.py`)**:
   - Tự động xóa sạch metadata gốc của công cụ dựng, gắn nhãn thiết bị iPhone/iOS hợp lệ, dịch chuyển nhẹ tần số âm thanh + thêm nhiễu nền siêu nhỏ (`-65dB`) và cắt ngẫu nhiên vài chục mili-giây cuối để tạo mã băm `SHA-256` độc nhất cho từng kênh.
3. **Không bao giờ rò rỉ IP thật**:
   - Mọi thao tác quét chỉ số xác minh (`tiktok_verified.py`), đổi hồ sơ (`tiktok_profile_ops.py`) và đăng bài (`tiktok_publisher.py`) đều bắt buộc đi qua đường hầm WireGuard riêng của kênh đó (`channel_tunnel`). Nếu không có VPN hoặc VPN không thông mạng, tác vụ sẽ từ chối chạy thay vì dùng mạng trực tiếp của máy chủ.

---

## 4. Bảo mật, Sao lưu & Vận hành VPS

### Bảo mật
- **Bắt buộc xác thực phiên đăng nhập**: Tất cả các API `/api/*` đều yêu cầu phiên đăng nhập hợp lệ (trừ `/api/auth/login`, `/api/auth/status`, `/api/health`).
- **Mã hóa dữ liệu nhạy cảm**: Toàn bộ Cookie kênh TikTok và khóa API đều được mã hóa bằng `SECRET_KEY` (Fernet) trong tệp `.env`.
- **Cảnh báo quan trọng**: Tuyệt đối không xóa hoặc thay đổi `SECRET_KEY` trong `.env` khi đã có dữ liệu kênh, vì toàn bộ Cookie đã mã hóa trong cơ sở dữ liệu sẽ không thể giải mã được nữa.

### Các tệp cần sao lưu định kỳ
1. Tệp cấu hình `.env` (chứa `SECRET_KEY`)
2. Cơ sở dữ liệu SQLite `bkt_web/bkt_manager.db`
3. Thư mục cấu hình VPN `bkt_web/vpn_configs/`
4. Thư mục hồ sơ trình duyệt `bkt_web/profiles/`

### Lưu ý khi đồng bộ mã nguồn lên VPS (`rsync`)
Khi đẩy code từ máy cá nhân lên VPS, **luôn loại trừ** dữ liệu vận hành trên VPS để tránh ghi đè mất cơ sở dữ liệu hoặc phiên trình duyệt đang chạy:

```bash
rsync -avz \
  --exclude '.git' \
  --exclude '.venv' \
  --exclude '.env' \
  --exclude 'bkt_web/bkt_manager.db*' \
  --exclude 'bkt_web/profiles/' \
  --exclude 'bkt_web/vpn_configs/' \
  --exclude 'bkt_web/uploads/' \
  --exclude 'bkt_web/storage/' \
  ./ tokmatrix:/opt/tokmatrix/
```

---

## 5. Kiểm thử (Testing)

Toàn bộ bộ kiểm thử tự động đều sử dụng mock cho các kết nối mạng ngoài, không gọi trực tiếp vào TikTok thật khi chạy test:

```bash
# Kiểm tra toàn bộ cú pháp JavaScript của giao diện Admin
for f in bkt_web/static/admin/js/*.js bkt_web/static/admin/js/pages/*.js; do node --check "$f"; done

# Kiểm tra các dịch vụ lõi, Gemini fallback chain và danh sách Worker nền
python3 -m unittest tests.test_gemini_service tests.test_workers_registry -q

# Kiểm tra phân tích dữ liệu TikTok xác minh, thống kê tài khoản và chẩn đoán mã ẩn
python3 -m unittest tests.test_tiktok_verified tests.test_account_stats tests.test_tiktok_metadata -q

# Kiểm tra trình xuất bản TikTok Studio (đóng hộp thoại đa ngôn ngữ, bộ gõ CJK, xử lý detached frame)
python3 -m unittest tests.test_publisher_modals -q

# Kiểm tra bộ công cụ đổi Username/Avatar và bộ công cụ Bắt Trend & Phóng Video
python3 -m unittest tests.test_tiktok_profile_ops tests.test_creator_toolkit -q

# Kiểm tra dây chuyền Remake & Engine hoạt hình 2D Native Vector
python3 -m unittest discover -s tests -p "test_remake*.py" -q
```
