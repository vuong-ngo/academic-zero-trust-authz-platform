# Dữ liệu mẫu — SRS-TTTN-K6: Phân quyền chi tiết cho LMS và CTĐT: Keycloak, OPA và Cedar

> Toàn bộ dữ liệu là giả lập, sinh bằng chương trình với hạt giống cố định. Không có người, tổ chức hay hệ thống thật.

## Mục đích

Cung cấp dữ liệu nghiệp vụ dùng chung (người dùng, đề cương hai Khoa, hai khóa học) và bảng ca kiểm thử cho ba bộ thực thi. Các tệp mẫu ban đầu được giữ làm tài liệu tham khảo. Policy đang dùng nằm trong [policies/](../../policies/README.md).

## Danh mục tệp

| Tệp | Nội dung | Phục vụ |
|---|---|---|
| `data.json` | Dữ liệu gốc; nạp vào OPA làm `data` | DR-01..DR-03 |
| `cases.yaml` | 15 ca có kết quả kỳ vọng (gồm ca biên) | FR-01..FR-06, NFR-02 |

Các tệp mẫu nằm trong `data/examples/`. [Cedar entities](../examples/cedar-entities.json) được dùng trong kiểm thử Rust. [Policy Cedar mẫu](../examples/cedar-policies.cedar) và [realm Keycloak mẫu](../examples/keycloak-realm.json) phục vụ tham khảo.

## Cách sử dụng

1. **Keycloak** dùng [hai tệp policy nguồn](../../policies/keycloak/README.md). Script theo [hướng dẫn dựng Keycloak](../../infrastructure/keycloak/README.md) tạo `infrastructure/keycloak/.runtime/import/k6-lab-realm.json` để Compose mount vào thư mục import của container.
2. **OPA** nạp policy từ `policies/opa/` và dữ liệu từ `data/sample/data.json`. Xem [hướng dẫn dựng OPA](../../infrastructure/opa/README.md).
3. **Cedar** nạp schema và policy từ `policies/cedar/`, rồi tạo entities từ `data/sample/data.json`. Xem [hướng dẫn dựng Cedar](../../infrastructure/cedar-service/README.md).
4. Bộ kiểm thử dùng chung đọc `cases.yaml` và gọi ba engine. Xem [hướng dẫn kiểm thử](../../tests/README.md).

## Kết quả mong đợi (đáp án để kiểm thử)

| Kiểm tra | Kết quả mong đợi |
|---|---|
| Tổng số ca | 15 (5 allow, 10 deny) |
| Ba engine trên cases.yaml | Cùng kết quả ở mọi ca (FR-06); ca lệch phải ghi nguyên nhân |
| CT06 (GV kiêm 2 khoa) | deny với Khoa phụ |
| LM09 (chủ thể lạ) | deny ở cả ba (mặc định từ chối) |

