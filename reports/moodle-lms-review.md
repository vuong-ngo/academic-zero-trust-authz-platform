# Rà soát Moodle lab theo quy định công khai của HCMUE

## Truy cập và kiến trúc

Nginx gateway là dịch vụ duy nhất công bố cổng ra host. Gateway chuyển tiếp HTTP tới Moodle Apache qua mạng `backend`. PostgreSQL, tiến trình cài đặt và cron dùng mạng nội bộ. PostgreSQL lưu dữ liệu nghiệp vụ, còn `moodledata` lưu tệp của Moodle. Hai thành phần dùng volume riêng. [Cấu hình Moodle Compose](../infrastructure/moodle/docker-compose.yml)

Gateway lắng nghe trên mọi giao diện IPv4 theo mặc định. `MOODLE_URL` là địa chỉ cố định mà trình duyệt dùng để truy cập. Lệnh `manage.sh network HTTP_URL` đặt địa chỉ lắng nghe, cổng công bố và URL Moodle trong `.env`. Cấu hình trên máy kiểm tra dùng `http://192.168.1.22:8080`. Lab phục vụ HTTP trong LAN. Triển khai công khai cần điểm vào HTTPS và tên DNS cố định. [Hướng dẫn truy cập LAN](../infrastructure/moodle/README.md#access-from-another-lan-device) · [Cách cấu hình URL của Moodle](https://docs.moodle.org/405/en/Configuration_file)

## Đối chiếu luồng học tập

Phạm vi tham chiếu là yêu cầu nghiệp vụ trong Quy định đào tạo và bồi dưỡng trực tuyến và các hướng dẫn VLE công khai của Trường Đại học Sư phạm TP.HCM. Đánh giá dựa trên mã nguồn, dữ liệu mẫu và test cấu hình của dự án. [Quy định HCMUE](https://panew.hcmue.edu.vn/images/Binh/Quy-dinh-dao-tao-boi-duong-truc-tuyen.pdf) · [Ví dụ tổ chức khóa học và kiểm tra của HCMUE](https://www.hcmue.edu.vn/vi/tin-tuc-su-kien/tin-tuc/thong-tin-sinh-vien/2593-sinh-ho-t-th-i-s-quy-iv-nam-2024)

| Nhóm nghiệp vụ | Phạm vi lab hiện tại | Cần xác minh hoặc bổ sung |
|---|---|---|
| Tài khoản, lớp học và phân quyền | Đăng nhập Moodle cục bộ, hai khóa mẫu, vai trò quản trị viên, giảng viên và sinh viên. Có dữ liệu ghi danh và ca đình chỉ ghi danh. | Đăng nhập bằng các vai trò trên trình duyệt và xác nhận quyền giữa hai lớp. Đồng bộ tài khoản, lớp và đăng ký học phần từ hệ thống đào tạo chưa triển khai. |
| Kế hoạch giảng dạy và học liệu | Mỗi khóa mẫu có trang kế hoạch, mục tiêu, chuỗi hoạt động, lịch đánh giá mẫu và trang học liệu song ngữ. | Giảng viên điều chỉnh lịch của từng lớp và bổ sung học liệu đa dạng theo đề cương thực tế. |
| Giao bài, nộp bài và chấm điểm | Assignment mẫu hỗ trợ nộp văn bản trực tuyến và thang điểm 100. Bài mới có hạn 7 ngày. | Kiểm tra luồng nộp bài, chấm và xem phản hồi qua trình duyệt. Giảng viên có thể bật nộp tệp và sửa hạn theo nhu cầu. |
| Trắc nghiệm, thảo luận và lớp học đồng bộ | Mỗi khóa mẫu có diễn đàn một chủ đề và quiz 3 câu, 1 lượt làm, 10 phút. | Nghiệm thu lượt làm quiz và phản hồi diễn đàn qua trình duyệt. Tích hợp lớp học đồng bộ qua Teams, Zoom hoặc Meet chưa có trong demo. |
| Theo dõi, báo cáo và lưu trữ | Có cron, gradebook, theo dõi hoàn thành hoạt động và script sao lưu database cùng `moodledata`. | Kiểm chứng phục hồi vào project riêng, báo cáo tiến độ và quy trình lưu hồ sơ theo Điều 11. |
| Liên kết với hệ thống phân quyền | Moodle áp dụng vai trò và ghi danh gốc. Decision API và ba engine chạy trong stack riêng. | SSO và áp dụng quyết định từ Decision API vào một thao tác trong Moodle vẫn là phần mở rộng của dự án. |

## Kịch bản nghiệm thu ưu tiên

1. Mở đúng `MOODLE_URL` từ thiết bị thứ hai trong LAN và xác nhận đăng nhập thành công.
2. Sinh viên đã ghi danh xem học liệu và nộp bài. Sinh viên khác lớp hoặc bị đình chỉ bị từ chối truy cập.
3. Giảng viên phụ trách chấm bài và gửi phản hồi. Sinh viên xem điểm và phản hồi của mình.
4. Làm quiz mẫu, kiểm tra điểm, trả lời diễn đàn và xác nhận trạng thái hoàn thành cập nhật.
5. Sao lưu, phục hồi vào một Compose project riêng rồi xác nhận có đủ khóa học, bài nộp và điểm.

36 test trên host đạt và PHP 8.3 kiểm tra cú pháp thành công. Trên Moodle 4.5.8 với PostgreSQL tạm, hai lần seed và kiểm tra sau mỗi lần đều thành công. Mỗi lần kiểm tra xác nhận 12 tổ hợp người dùng và khóa học. Database có hai quiz giới hạn 600 giây với tổng cộng sáu câu hỏi. Seed lại giữ ID các hoạt động và nội dung kế hoạch được sửa thử.

Các quy trình học vụ, thẩm định và báo cáo chính thức vẫn thuộc phạm vi triển khai của trường. Docker daemon từ chối truy cập ở lần áp dụng, nên trình duyệt và gateway LAN của stack đang dùng chưa được nghiệm thu với image mới.
