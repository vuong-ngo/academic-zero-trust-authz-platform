# Lệnh kiểm thử và nghiệm thu

| Lệnh | Phạm vi |
|---|---|
| `bash scripts/check-compose.sh` | Kiểm tra phiên bản Compose, stack gốc và năm stack riêng bằng cấu hình mẫu. Chạy được trước khi tạo `.env` hoặc realm. |
| `bash scripts/run-tests.sh` | Chạy test API/policy, hạ tầng Compose và Moodle trên host. Cần Python 3 và Docker Compose CLI. |
| `python3 scripts/verification/verify_engines.py keycloak opa cedar --wait` | Đối chiếu kết quả trực tiếp qua HTTP của ba engine. |
| `python3 scripts/verification/verify_conformance.py --wait --export-evidence` | Kiểm chứng qua Decision API và xuất bằng chứng quyết định, audit và lý do từ chối. |
| `python3 scripts/verification/benchmark_engines.py --export-evidence` | Đo độ trễ qua Decision API và xuất số liệu benchmark. |

Test HTTP cần stack đang chạy. Kiểm thử Rust, OPA và smoke test Moodle có lệnh riêng trong [hướng dẫn kiểm thử](../docs/verification/testing-guide.md). Xem thêm [công cụ nghiệm thu](verification/README.md) và [cấu trúc repo](../docs/architecture/repository-layout.md).
