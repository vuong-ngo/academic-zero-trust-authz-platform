# Hạ tầng triển khai

Mỗi dịch vụ có một thư mục triển khai với `docker-compose.yml`, `.env.example` và hướng dẫn riêng. Compose ở gốc repo kết hợp Decision API, Keycloak, OPA và Cedar trên mạng `authz_net`. Moodle chạy trong project `k6-moodle-lab` với gateway, cơ sở dữ liệu và cron riêng. [Compose gốc](../docker-compose.yml)

## Cấu trúc thư mục

```text
infrastructure/
├── decision-api/
│   └── docker/app.Dockerfile
├── cedar-service/
│   └── docker/app.Dockerfile
├── keycloak/
│   ├── docker-compose.db.yml
│   └── scripts/render_realm.py
├── opa/
├── moodle/
│   ├── docker-compose.db.yml
│   ├── config/        # Cấu hình Moodle, Nginx và PHP
│   ├── container/     # Bootstrap, cron và healthcheck trong container
│   ├── docker/        # Dockerfile của Moodle và gateway
│   ├── fixtures/      # Dữ liệu demo Moodle
│   ├── scripts/       # Cấu hình, sao lưu và kiểm tra HTTP từ host
│   ├── tests/
│   └── manage.sh
└── tests/             # Kiểm tra cấu hình xuyên suốt các stack
```

| Dịch vụ | Cổng mặc định | Cấu hình và đầu vào |
|---|---|---|
| Decision API | `127.0.0.1:8000` | [Hướng dẫn](decision-api/README.md) · [Dockerfile](decision-api/docker/app.Dockerfile) · [Mã nguồn và build context](../src/decision-api/) |
| Cedar | `127.0.0.1:8182` | [Hướng dẫn](cedar-service/README.md) · [Dockerfile](cedar-service/docker/app.Dockerfile) · [Mã nguồn và build context](../src/cedar-service/) · [Policy](../policies/cedar/) |
| Keycloak | `127.0.0.1:8081` | [Hướng dẫn](keycloak/README.md) · [PostgreSQL](keycloak/docker-compose.db.yml) · [Policy nguồn](../policies/keycloak/README.md) |
| OPA | `127.0.0.1:8181` | [Hướng dẫn](opa/README.md) · [Policy](../policies/opa/) · [Dữ liệu chung](../data/sample/data.json) |
| Moodle | `0.0.0.0:8080` qua gateway, địa chỉ truy cập theo `MOODLE_URL` | [Hướng dẫn](moodle/README.md) · [PostgreSQL](moodle/docker-compose.db.yml) · [Cấu hình ứng dụng](moodle/config/) |

Dockerfile nằm trong `docker/` của stack. Các tệp `.dockerignore` của API và Cedar nằm ở gốc build context tương ứng trong `src/`, nơi Docker đọc chúng. Cả hai cấu hình Compose phân giải `build.dockerfile` tương đối từ `build.context`. [Docker Compose build](https://docs.docker.com/reference/compose-file/build/) · [Docker build context](https://docs.docker.com/build/concepts/context/)

## Kiểm tra theo loại thay đổi

| Khi sửa | Tệp hoặc hành vi cần đối chiếu |
|---|---|
| `docker-compose.yml` hoặc `.env.example` | So sánh cả stack riêng và Compose gốc nếu dịch vụ được `include`. Đối chiếu cổng, mount, healthcheck và giá trị mặc định. `.env` cục bộ của Keycloak và Moodle được tạo riêng, quyền `0600`. |
| `docker/` | Kiểm tra build context, nguồn của các lệnh `COPY` và `.dockerignore`. Build lại image của dịch vụ đã đổi. |
| `docker-compose.db.yml` hoặc tên project | Kiểm tra mạng database nội bộ và volume mà project đang dùng. Tên project của Compose gốc và Keycloak chạy riêng tạo hai volume PostgreSQL khác nhau. [Vòng đời realm](keycloak/README.md#apply-changes-to-a-realm) |
| Policy hoặc dữ liệu mẫu | So sánh đường dẫn nguồn, mount và cách nạp lại của từng engine. Realm Keycloak được sinh vào `keycloak/.runtime/import/`. Chạy lại bộ ca chung sau khi cập nhật. [Hướng dẫn kiểm thử](../docs/verification/testing-guide.md) |
| Cấu hình, script hoặc fixtures Moodle | Kiểm tra stack Moodle riêng và chạy smoke test qua `manage.sh`. [Lệnh vận hành Moodle](moodle/README.md#operate-the-lab) |

Chạy từ gốc repo để kiểm tra cấu hình và đường dẫn. Các lệnh này dùng Compose CLI và Python trên host.

```bash
bash scripts/check-compose.sh  # Compose v2.32.4 là mốc tương thích đã kiểm chứng
bash scripts/run-tests.sh
```

Các test hạ tầng kiểm tra cấu hình khi gọi từ gốc repo và từ từng thư mục stack, đồng thời đối chiếu Dockerfile, build context và mount với Compose gốc. Quy trình build và kiểm tra container đang chạy nằm trong [hướng dẫn kiểm thử và nghiệm thu](../docs/verification/testing-guide.md).
