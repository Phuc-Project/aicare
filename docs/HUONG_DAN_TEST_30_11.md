# Hướng dẫn kiểm thử bản sửa 30/11

Bản này xử lý các góp ý của khách hàng ngày 30/11. Mỗi mục ghi rõ đã sửa gì và cách tự kiểm tra.

## 1. Quản trị viên xem được mật khẩu

- Vào `/admin`, chọn tab **🔑 TẤT CẢ TÀI KHOẢN**, bấm **👁 Xem** ở cột *Mật khẩu*. Bấm **🙈 Ẩn** để che lại.
- Mỗi lần xem đều được ghi vào nhật ký kiểm toán (`audit_events`, hành động `VIEW_PASSWORD`).
- Mật khẩu xem được với các tài khoản: tạo trên web admin, đăng ký người nhà trong app tại nhà, đặt lại bằng nút 🔑, tài khoản tạo từ biến môi trường (`AICARE_BOOTSTRAP_*`, `AICARE_ADMIN_PASSWORD`).
- Tài khoản cũ có từ trước bản này sẽ hiện *(chưa có bản xem)*. Mật khẩu sẽ hiện sau lần đăng nhập kế tiếp của tài khoản đó, hoặc admin bấm **🔑 Đặt lại mật khẩu**.
- Đăng nhập vẫn kiểm tra bằng hash một chiều. Bản để xem được mã hoá (Fernet). Khoá lấy từ biến `AICARE_PASSWORD_VAULT_KEY`. Nếu không đặt biến này, khoá được tạo tự động trong tệp `.password_vault.key` cạnh database.

## 2. Video minh chứng cho ban giám khảo

Nút "🔴 Quay Video Minh Chứng" trong app và script `record_elderly_evidence_videos.py` đã được gỡ bỏ. Video cho ban giám khảo nên quay sẵn bằng phần mềm quay màn hình, ví dụ Xbox Game Bar (`Win + Alt + R`) hoặc OBS, kèm một điện thoại quay cảnh thật. Kịch bản gợi ý, mỗi cảnh dài 30–60 giây:

| # | Cảnh | Trên màn hình phải thấy |
|---|---|---|
| 1 | Đăng ký người cao tuổi, rồi đăng ký lại đúng khuôn mặt đó | Cảnh báo "Khuôn mặt đã tồn tại", hệ thống huỷ đăng ký |
| 2 | Người đứng, ngồi rồi nằm trước camera | Khung xương và nhãn tư thế đổi theo |
| 3 | Mất thăng bằng, ngã **lên đệm hoặc giường**, có người đứng cạnh | Cảnh báo ngã trên app. Cổng người nhà hiện cảnh báo, email được gửi |
| 4 | Đến giờ thuốc: tay phải đưa viên thuốc (đạo cụ) lên miệng, há miệng | "ĐÃ GHI NHẬN UỐNG THUỐC". Web ghi lần uống là đã uống |
| 5 | Nói "Mấy giờ rồi", "Tôi đã uống thuốc rồi", "Gọi con giúp tôi" | Chữ nhận diện được, câu trả lời bằng giọng nói, yêu cầu hiện ở cổng người nhà |
| 6 | Mở web trên điện thoại (mục 4 bên dưới) | Camera điện thoại vẽ khung xương. Nói bằng micro điện thoại |
| 7 | Cổng admin: xem mật khẩu. Cổng bác sĩ: kê đơn | Thao tác thật trên web |

Lưu ý an toàn: không cho người cao tuổi ngã thật xuống sàn cứng. Dùng người trẻ diễn trên đệm.

## 3. Nhận giọng nói trên app máy tính (đã tìm ra và sửa 3 lỗi)

1. **Nói to hoặc ghé sát micro thì luôn báo lỗi "Audio vượt giới hạn hoặc bị clipping".** Khi micro thu ở 44,1 kHz rồi đổi về 16 kHz, bộ lọc làm biên độ vượt quá 1.0 và engine từ chối bản ghi. Lỗi này đã tái hiện được trên máy thật: phát câu "Tôi đã uống thuốc rồi" qua loa, thu qua micro Realtek. Sau khi sửa, app nhận đúng `TÔI ĐÃ UỐNG THUỐC RỒI`.
2. **Bấm micro chỉ báo "Hãy chọn hồ sơ người bệnh trước khi nói".** Trước đây phải nhận diện được khuôn mặt thì mới cho nói. Vì vậy khi không có camera thì giọng nói không bao giờ chạy. Bây giờ, nếu chưa thấy mặt, app dùng người đang hiển thị trong lịch hôm nay.
3. **Đã nhận ra chữ nhưng không thực hiện lệnh ("ngữ cảnh đã đổi").** Lịch thuốc tự làm mới trong lúc người dùng đang nói, khiến lệnh bị bỏ. Bây giờ lệnh dùng dữ liệu mới nhất của cùng người bệnh. Nếu đổi sang người khác thì lệnh vẫn bị huỷ.

Ngoài ra: app chờ 1,2 giây im lặng mới tự dừng ghi âm (trước là 0,9 giây), để người cao tuổi ngắt quãng giữa các từ không bị cắt. Nếu người dùng nói ngay sau khi bấm, tiếng nói không còn bị coi là tiếng ồn nền.

Cách thử: chạy app, bấm **🎙 NHẬN GIỌNG NÓI** rồi nói "Mấy giờ rồi". Nếu vẫn lỗi, chạy `python scripts/check_local_microphone.py` để xem micro đang dùng, và kiểm tra thư mục `data/models/sherpa-onnx-zipformer-vi-30M-int8-2026-02-09` có đủ 4 tệp. Nếu thiếu, chạy lại `deploy/windows/Setup.cmd`.

## 4. Bản web và bản điện thoại: trang mới `/home` ("Thiết bị tại nhà")

Điện thoại hoặc laptop mở trình duyệt và trở thành thiết bị tại nhà, không cần cài app:

- **Camera** (camera sau/trước của điện thoại, webcam laptop, hoặc **tệp video có sẵn**): MediaPipe chạy ngay trong trình duyệt và vẽ khung xương lên hình. Chỉ toạ độ khung xương được gửi lên máy chủ. Máy chủ dùng **cùng bộ não AI** với app máy tính để theo dõi tư thế, phát hiện ngã và giám sát uống thuốc. Đến giờ thuốc, trang tự chuyển sang theo dõi tay và miệng.
- **Giọng nói**: bấm "🎙 Bấm rồi nói" và nói tiếng Việt (nhận giọng của Chrome hoặc Safari, cần Internet). Ví dụ: "Mấy giờ rồi", "Hôm nay thứ mấy", "Tôi đã uống thuốc rồi" (trang hỏi xác nhận), "Gọi bác sĩ", "Gọi con giúp tôi", "Cứu tôi với" (gửi yêu cầu và email cho người nhà hoặc bác sĩ). Nếu không nói được thì gõ chữ.
- **Thuốc hôm nay**: có nút "Đã uống".

Cách mở:

- Trên trang đăng nhập, bấm **📱 Dùng điện thoại/laptop làm thiết bị tại nhà**, rồi đăng nhập bằng tài khoản **người nhà**.
- Hoặc trong cổng người nhà, bấm **📱 Thiết bị tại nhà**.
- Muốn cài như ứng dụng trên điện thoại: Chrome Android chọn ⋮ → *Thêm vào màn hình chính*. iPhone mở bằng Safari, chọn Chia sẻ → *Thêm vào MH chính*.

**Quan trọng về https:** điện thoại chỉ cho mở camera và micro trên trang `https://`. Vì vậy:

- Thử trên điện thoại thì dùng địa chỉ Render (`https://<tên-service>.onrender.com/home`). Phải `git push` để Render tự deploy bản mới (`autoDeploy` đang bật).
- Thử trên laptop thì `http://localhost:8080/home` chạy được luôn, vì localhost được coi là an toàn.
- Mở `http://192.168.x.x:8080` từ điện thoại thì camera sẽ bị chặn. Đây là quy định của trình duyệt, không phải lỗi của app.

## 5. Thử camera khi không có webcam rời

| Cách | Làm thế nào |
|---|---|
| Webcam có sẵn của laptop | App máy tính: **📹 Nguồn Camera** → *Quét camera USB* (camera laptop là #0). Web: chọn *Camera trước / webcam laptop* |
| Điện thoại làm camera cho app máy tính | Cài app **IP Webcam** (Android) hoặc **DroidCam**, cho điện thoại và máy tính cùng mạng Wi-Fi. Trong app máy tính: **📹 Nguồn Camera** → *Nhập URL RTSP/HTTP* → `http://<IP-điện-thoại>:8080/video` |
| Điện thoại tự làm thiết bị | Mở trang `/home` trên điện thoại (mục 4) |
| Không có camera nào | App máy tính: **📹 Nguồn Camera** → *Chọn tệp video*. Web: chọn *Tệp video có sẵn*. Dùng một video quay người đứng, ngồi, ngã |

## 6. Kiểm tra tự động đã chạy

- `tests/test_customer_feedback_3011.py` (14 test): xem mật khẩu, đặt lại mật khẩu, nhật ký xem, chặn người không phải admin, không hiện mật khẩu chưa áp dụng; thiết bị web gửi toạ độ, đọc lệnh, trả lời giọng nói, hỏi xác nhận trước khi gọi người nhà, chống gửi lặp, chặn tài khoản chỉ xem; ghi âm to không vượt ngưỡng.
- Chạy thử bằng trình duyệt Chrome thật, khung hình 412 px như điện thoại: đăng nhập người nhà → `/home` → hỏi "Mấy giờ rồi" (trả lời đúng giờ) → "Gọi con giúp tôi" (yêu cầu được tạo) → bật camera giả của Chrome: tải xong MediaPipe, gửi toạ độ lên máy chủ thành công. Cổng admin: bấm 👁 Xem hiện đúng mật khẩu.
- Chưa kiểm thử với người thật đứng trước camera điện thoại. Việc này cần làm khi quay video ở mục 2.
