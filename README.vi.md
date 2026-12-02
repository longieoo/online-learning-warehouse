# Kho dữ liệu Hệ thống Học trực tuyến (Online Learning Warehouse)

[![Warehouse checks](https://github.com/longieoo/online-learning-warehouse/actions/workflows/smoke.yml/badge.svg)](https://github.com/longieoo/online-learning-warehouse/actions/workflows/smoke.yml)

> [English version (README.md)](README.md)

Hệ thống kho dữ liệu phân tích từ **PostgreSQL sang ClickHouse** cho nền tảng học trực tuyến (*E-Learning*), được thiết kế với cơ chế nạp tăng dần theo giao dịch, lưu lịch sử học viên (**SCD Type 2** + `ASOF JOIN`), **cổng kiểm tra chất lượng 123 tiêu chí (fail-closed)**, khả năng khôi phục khi gián đoạn công bố bảng, bộ đo kiểm hiệu năng tương đương hai hệ quản trị và **Streamlit Dashboard 6 trang**.

Dự án được khởi nguồn từ đồ án kỹ thuật Kho dữ liệu (`DAE1408`, Học viện Công nghệ Bưu chính Viễn thông - PTIT) và được chuẩn hóa thành mã nguồn portfolio có khả năng tái lập hoàn toàn trên Docker với dữ liệu giả lập (~5,72 triệu dòng nguồn giai đoạn 2022–2024 ở cấu hình đầy đủ), không chứa dữ liệu người học thật.

![Tổng quan doanh thu và ghi danh trên Streamlit Dashboard](docs/images/dashboard-overview.jpg)

---

## Mục lục

1. [Trọng tâm kỹ thuật & Bảo đảm độ tin cậy](#1-trọng-tâm-kỹ-thuật--bảo-đảm-độ-tin-cậy)
2. [Kiến trúc hệ thống & Dòng chảy dữ liệu](#2-kiến-trúc-hệ-thống--dòng-chảy-dữ-liệu)
3. [Mô hình hóa đa chiều (Galaxy Schema & SCD Type 2)](#3-mô-hình-hóa-đa-chiều-galaxy-schema--scd-type-2)
4. [Chịu lỗi, Chất lượng dữ liệu & Khôi phục sự cố](#4-chịu-lỗi-chất-lượng-dữ-liệu--khôi-phục-sự-cố)
5. [Khai thác phân tích, 10 Báo cáo CSV & Streamlit Dashboard](#5-khai-thác-phân-tích-10-báo-cáo-csv--streamlit-dashboard)
6. [Đo kiểm hiệu năng (ClickHouse vs PostgreSQL) & Bằng chứng kiểm thử](#6-đo-kiểm-hiệu-năng-clickhouse-vs-postgresql--bằng-chứng-kiểm-thử)
7. [Hướng dẫn cài đặt & Chạy thử cục bộ](#7-hướng-dẫn-cài-đặt--chạy-thử-cục-bộ)
8. [Truy vấn trực tiếp PostgreSQL & ClickHouse Play](#8-truy-vấn-trực-tiếp-postgresql--clickhouse-play)
9. [Cấu trúc mã nguồn](#9-cấu-trúc-mã-nguồn)
10. [Phạm vi, Giới hạn & Tài liệu chi tiết](#10-phạm-vi-giới-hạn--tài-liệu-chi-tiết)

---

## 1. Trọng tâm kỹ thuật & Bảo đảm độ tin cậy

Đưa dữ liệu từ OLTP sang kho phân tích chỉ là bước đầu. Trọng tâm kỹ thuật của kho mã nguồn này là **tính đúng đắn và khả năng tự phục hồi của pipeline** khi gặp dữ liệu bẩn, chạy lại nhiều lần, thay đổi schema hoặc dừng đột ngột:

- **Không âm thầm bỏ sót dòng lỗi (`quarantine.quarantine_records`)**: Các bản ghi vi phạm hợp đồng dữ liệu hoặc quy tắc nghiệp vụ được tách riêng kèm mã lỗi, lý do và nguyên bản JSON. Dòng sạch trong cùng lô vẫn đi vào kho bình thường; bản cập nhật lỗi không được ghi đè lên bản ghi sạch trước đó trong Silver.
- **Nạp tăng dần đầy đủ theo ranh giới giao dịch (`oltp.change_journal` + safe XID)**: Trigger trên nguồn ghi nhận thao tác thêm/sửa/xóa ngay trong cùng transaction nghiệp vụ. Pipeline chỉ trích xuất các transaction ID nhỏ hơn `pg_snapshot_xmin(pg_current_snapshot())`, tránh bỏ sót giao dịch mở lâu nhưng commit muộn khi giao dịch đến sau đã commit trước.
- **Kiểm tra ứng viên nguyên tử & khôi phục khi công bố (`gold_build` → `gold`)**: Mỗi lần dựng kho mới tạo một database tạm hoàn chỉnh (`gold_build`), buộc vượt qua **123 kiểm tra tự động** (số dòng, duy nhất khóa chính, khóa ngoại, tính liên tục SCD2, đối soát doanh thu VND lệch 0 đồng và mã băm toàn cột), lưu kế hoạch hoán đổi UUID xuống PostgreSQL rồi mới đổi sang `gold`.
- **Mô hình hóa đa chiều chuẩn hạt (Galaxy Schema)**: Bốn bảng Fact độc lập tách riêng theo mức chi tiết giúp tránh nhân bản doanh thu khi kết hợp ghi danh, thanh toán, học bài và làm kiểm tra trên bảy chiều dùng chung.

---

## 2. Kiến trúc hệ thống & Dòng chảy dữ liệu

Hệ thống chạy cục bộ qua Docker Compose gồm **PostgreSQL 16.6**, **ClickHouse 24.8.14.39**, container **runner** Python 3.12 cho ETL/báo cáo/benchmark và container **Streamlit** Dashboard.

| Tầng dữ liệu | Nơi lưu trữ | Nhiệm vụ chính |
|---|---|---|
| **Nguồn tác nghiệp (OLTP)** | PostgreSQL `learning_oltp.oltp` | 11 bảng chuẩn hóa 3NF cùng trigger nhật ký thay đổi `oltp.change_journal` |
| **Khu cách ly lỗi (Quarantine)** | PostgreSQL `dwh_staging.quarantine` | Lưu các dòng bị từ chối kèm mã lỗi, lý do và payload JSON gốc để đối soát |
| **Tầng làm sạch (Silver)** | PostgreSQL `dwh_staging.silver` | Lưu bản ghi hợp lệ hiện hành đã chuẩn hóa kiểu dữ liệu và khử trùng lặp |
| **Điều phối & Watermark** | PostgreSQL `dwh_staging.staging` | Lưu mốc XID an toàn, revision/tombstone theo khóa, delta chờ xử lý và kế hoạch hoán đổi |
| **Kho tạm kiểm tra** | ClickHouse `gold_build` | Dựng toàn bộ ứng viên Fact/Dimension và chạy 123 kiểm tra trước khi công bố |
| **Kho phân tích chính (Gold)** | ClickHouse `gold` | 4 bảng Fact, 7 bảng Dimension dùng chung, 2 bảng tổng hợp và materialized view |
| **Bản sao đối chứng** | PostgreSQL `dwh_staging.benchmark` | Bản sao giống hệt 11 bảng Gold (đã kiểm khớp SHA-256 toàn dòng) phục vụ benchmark |

![Kiến trúc ba tầng và các thành phần phục vụ báo cáo](docs/images/architecture-layers.png)

```mermaid
flowchart LR
  O[(PostgreSQL OLTP)] --> J[Transactional change journal]
  O --> E[Python extraction & validation]
  J --> E
  E --> Q[(Quarantine)]
  E --> S[(PostgreSQL Silver)]
  S --> B[ClickHouse gold_build]
  B --> G{123-check quality gate}
  G -->|pass| P[Recoverable table exchange]
  G -->|fail| K[Keep committed Gold]
  P --> W[(ClickHouse Gold)]
  W --> D[Streamlit dashboard]
  W --> R[10 CSV reports]
  W --> C[PostgreSQL benchmark mirror]
```

---

## 3. Mô hình hóa đa chiều (Galaxy Schema & SCD Type 2)

### 3.1. Galaxy Schema: 4 bảng sự kiện & 7 chiều dùng chung

Bốn quy trình nghiệp vụ (ghi danh, thanh toán, hoàn thành bài giảng, làm bài kiểm tra) có độ mịn khác nhau. Việc tách thành **4 bảng Fact độc lập** liên kết qua **7 bảng Dimension dùng chung** ngăn lỗi cộng lặp số liệu tài chính khi nối nhiều hoạt động.

![Sơ đồ ánh xạ từ 11 bảng OLTP sang Galaxy Schema](docs/images/oltp-to-gold-mapping.png)

![Kiến trúc tổng thể Galaxy Schema gồm 4 Fact và 7 Dimension](docs/images/galaxy-schema.png)

| Bảng Fact (ClickHouse) | Một dòng đại diện cho | Các chiều liên kết | Chỉ số đo lường chính |
|---|---|---|---|
| `fact_enrollments` (`ReplacingMergeTree`) | 1 lượt ghi danh (luôn giữ trạng thái mới nhất) | Học viên, Khóa học, Giảng viên, Ngày ghi danh & Hoàn thành | `lessons_completed`, `is_completed` |
| `fact_payments` (`MergeTree`) | 1 giao dịch thanh toán học phí | Học viên, Khóa học, Giảng viên, Phương thức TT, Ngày thanh toán | `original_vnd`, `discount_vnd`, `charged_vnd`, `refunded`, `net_vnd` |
| `fact_lesson_completions` (`MergeTree`) | 1 bài giảng đã học xong | Học viên, Khóa học, Bài giảng, Ngày hoàn thành | `time_spent_seconds` |
| `fact_quiz_attempts` (`MergeTree`) | 1 lần nộp bài kiểm tra | Học viên, Khóa học, Đề kiểm tra, Ngày làm bài | `attempt_number`, `correct_count`, `total_questions`, `is_passed` (≥70%) |

![Quy mô bốn bảng sự kiện ở snapshot đầy đủ 5,72 triệu dòng](docs/images/fact-scale.png)

### 3.2. Khoan chéo liên bảng sự kiện (Drill-Across)

Khi cần đặt doanh thu (`fact_payments`) cạnh số lượt ghi danh và hoàn thành (`fact_enrollments`), truy vấn gom nhóm độc lập từng bảng Fact về chung mức `(course_sk, date_sk)` trước khi ghép lại để tránh nhân bản số liệu:

![Kỹ thuật khoan chéo Fact-to-Fact Drill-Across](docs/images/drill-across.png)

### 3.3. Lịch sử học viên (SCD Type 2 + `ASOF JOIN`) & `ReplacingMergeTree`

- **SCD Type 2 với `ASOF JOIN`**: `dim_user` lưu lịch sử nâng hạng tài khoản và đổi thành phố của học viên theo khoảng nửa mở `[valid_from, valid_to)` (mốc hiện hành `2100-01-01`). Khi nạp Fact, hệ thống dùng `ASOF LEFT JOIN` theo đúng thời điểm phát sinh sự kiện để giữ nguyên bối cảnh lịch sử. Khi đếm số người học duy nhất, các truy vấn luôn dùng mã tự nhiên `user_id`, không dùng `user_sk`.

![Cơ chế SCD Type 2 và ASOF JOIN theo mốc thời gian sự kiện](docs/images/scd2-asof-join.png)

- **Cập nhật tiến độ ghi danh bằng `ReplacingMergeTree`**: Thay đổi trạng thái ghi danh được ghi nhận bằng phiên bản mới có `dw_updated_at` lớn hơn trong `fact_enrollments` (`ReplacingMergeTree`), tránh cập nhật tại chỗ tốn kém trên lưu trữ cột.

![Cơ chế gộp phiên bản và khử trùng lặp bằng ReplacingMergeTree](docs/images/replacing-mergetree.png)

---

## 4. Chịu lỗi, Chất lượng dữ liệu & Khôi phục sự cố

1. **Điều phối đồng thời bằng Advisory Lock (`etl/common.py`)**:  
   Tiến trình ghi giữ khóa độc quyền trên PostgreSQL; xuất báo cáo và Dashboard dùng khóa chia sẻ để không đọc trúng thời điểm hoán đổi bảng. Nếu tiến trình bị ngắt đột ngột, kết nối đóng lại và khóa được giải phóng tự động.

   ![Cơ chế khóa phối hợp ghi/đọc PostgreSQL Advisory Lock](docs/images/advisory-lock.png)

2. **Nạp tăng dần an toàn theo Safe-XID (`oltp/change_journal.sql`, `etl/stage.py`, `etl/watermark.py`)**:  
   Pipeline lấy mốc giao dịch an toàn `pg_snapshot_xmin(pg_current_snapshot())`, kiểm tra thứ tự revision theo từng khóa và giữ tombstone cho bản ghi đã xóa để lần chạy lại cũ không làm "sống lại" dòng đã xóa.

   ![Xử lý giao dịch hoàn tất chậm với ranh giới XID an toàn](docs/images/late-commit-watermark.png)

3. **Schema Guard & Quarantine (`etl/schema_guard.py`, `etl/validator.py`, `etl/stage.py`)**:  
   Cột nguồn bổ sung ngoài hợp đồng được bỏ qua an toàn; thiếu cột bắt buộc hoặc sai kiểu dữ liệu sẽ dừng trước khi dựng kho. Dòng vi phạm quy tắc (`ERR_INVALID_EMAIL`, `ERR_NEGATIVE_AMOUNT`, `ERR_INVALID_AMOUNT`, `ERR_INVALID_SCORE`, `ERR_TIME_INCONSISTENCY`...) được chuyển vào `quarantine.quarantine_records` và tự đánh dấu đã xử lý khi nguồn được sửa đúng. Xem thêm [Data Quality & Quarantine](docs/data_quality.md).

   ![Cơ chế cách ly dữ liệu lỗi vào Quarantine](docs/images/quarantine-flow.png)

4. **Cổng kiểm tra 123 tiêu chí, mã băm toàn cột & khôi phục sau sự cố (`etl/validate.py`, `etl/load_clickhouse.py`)**:  
   Mọi bản dựng `gold_build` phải qua đủ 123 kiểm tra (bao gồm đối soát 0 đồng doanh thu với `silver.payments` và mã băm mọi cột). Lần chạy tăng dần rỗng vẫn kiểm tra lại dấu vân tay nội dung Gold trước khi tái sử dụng. Kế hoạch hoán đổi lưu bền trong PostgreSQL cho phép tự khôi phục nếu quá trình đổi bảng bị ngắt giữa chừng.

   ![Cơ chế lưu kế hoạch và khôi phục khi ngắt giữa quá trình đổi bảng](docs/images/crash-recovery-flow.png)

---

## 5. Khai thác phân tích, 10 Báo cáo CSV & Streamlit Dashboard

### 5.1. Bảy cặp truy vấn đối chiếu Q1–Q7 (`benchmark/sql/`)

| Mã | Tên truy vấn | Kỹ thuật kiểm chứng | Nội dung phân tích |
| :---: | :--- | :--- | :--- |
| **Q1** | `Q1_monthly_revenue` | Gom nhóm thời gian | Số lượt thanh toán và doanh thu thuần theo từng năm, tháng |
| **Q2** | `Q2_slice_category` | Cắt lát theo chiều | Doanh thu thuần và hoàn tiền Quý 1/2024 cho khóa cơ bản & trung cấp |
| **Q3** | `Q3_four_dimensions` | Nối 4 bảng chiều | Doanh thu theo năm, danh mục khóa học, chuyên môn giảng viên và phương thức TT |
| **Q4** | `Q4_window_running_total` | Hàm cửa sổ | Doanh thu cộng dồn qua từng tháng trong năm |
| **Q5** | `Q5_cube` | Khối tổng hợp `CUBE` | Tổng hợp mọi tổ hợp Năm × Danh mục kèm tổng con và tổng chung |
| **Q6** | `Q6_drill_across` | Khoan chéo 2 bảng Fact | So sánh doanh thu (`fact_payments`) và lượt ghi danh/hoàn thành (`fact_enrollments`) |
| **Q7** | `Q7_learning_full_scan` | Quét bảng lớn + `COUNT(DISTINCT)` | Tổng giờ học, lượt học xong và số học viên duy nhất theo danh mục |

### 5.2. Bộ 10 báo cáo CSV tự động (`analytics/queries.sql`, `analytics/reports.py`)

Lệnh `cli.py reports` xuất đồng bộ 10 file CSV (`R01_revenue_rollup` đến `R10_learning_time`) vào `artifacts/reports/<export_id>/` kèm `manifest.json` chứa số dòng và mã băm SHA-256 từng file.

### 5.3. Giao diện Streamlit Dashboard 6 trang (`demo/app.py`)

Chạy tại `http://localhost:8501` gồm 6 trang bằng tiếng Anh (*Overview*, *Finance*, *Learning*, *Quizzes*, *Markets*, *Quality & operations*) với bộ lọc thời gian/danh mục, so sánh kỳ trước, tìm kiếm bài kiểm tra, xuất CSV an toàn công thức và theo dõi Quarantine.

![Phân tích bài kiểm tra và tìm kiếm quiz trên Streamlit Dashboard](docs/images/dashboard-quizzes.jpg)

![Trang Quality & operations theo dõi 123 kiểm tra và Quarantine](docs/images/dashboard-operations.jpg)

---

## 6. Đo kiểm hiệu năng (ClickHouse vs PostgreSQL) & Bằng chứng kiểm thử

> **Phân tách rõ phạm vi đo:** Kho tài liệu tách biệt **lần chạy thực tế 5,72 triệu dòng** (02/12/2026) với **bộ kiểm thử cô lập mẫu nhỏ 5.000 enrollments** (`scripts/verify.py`), đồng thời giữ nguyên mốc lịch sử tháng 11/2026 tại [docs/verification/README.md](docs/verification/README.md).

### 6.1. Benchmark quy mô lớn 5,72 triệu dòng (02/12/2026)

Đo trên **11 bảng Gold đối chứng** đã khớp 100% mã băm SHA-256 toàn dòng và kết quả multiset từng truy vấn (`2` lượt làm nóng + `5` lượt đo luân phiên trên cùng máy Docker; PostgreSQL giới hạn `2 GiB` RAM, ClickHouse `3 GiB` RAM, `4` CPU quota, không xả cache — chi tiết đầy đủ tại [docs/verification/benchmark-20261202.md](docs/verification/benchmark-20261202.md)):

| Truy vấn | PostgreSQL trung vị (ms) | ClickHouse trung vị (ms) | Tỷ số PG / CH |
|---|---:|---:|---:|
| `Q1_monthly_revenue` | 47.681 | 11.147 | **4.28x** |
| `Q2_slice_category` | 10.754 | 8.263 | **1.30x** |
| `Q3_four_dimensions` | 107.354 | 44.367 | **2.42x** |
| `Q4_window_running_total` | 40.340 | 11.709 | **3.45x** |
| `Q5_cube` | 219.785 | 21.311 | **10.31x** |
| `Q6_drill_across` | 61.896 | 14.200 | **4.36x** |
| `Q7_learning_full_scan` | 5,203.313 | 145.043 | **35.87x** |

Trên cùng 11 bảng đối chứng, PostgreSQL chiếm **985,34 MiB** (gồm cả index), trong khi ClickHouse chiếm **148,50 MiB** trên đĩa (**389,70 MiB** dữ liệu cột chưa nén).

![So sánh thời gian trung vị Q1 đến Q6](docs/images/bench-q1-q6.png)

![So sánh thời gian quét toàn bảng Q7](docs/images/bench-q7.png)

![Tỷ số thời gian trung vị PostgreSQL trên ClickHouse](docs/images/bench-speedup.png)

![Dung lượng dữ liệu theo ranh giới đo đã ghi nhận](docs/images/bench-storage.png)

### 6.2. Kiểm thử vận hành thực tế & Bộ kiểm thử cô lập 12 bước (02/12/2026)

- **Kiểm thử vận hành trên cụm 5,72 triệu dòng**: Đã chạy thực tế nạp tăng dần `+10.000` lượt làm kiểm tra, cập nhật bản ghi cũ kết hợp khử trùng lặp qua `ReplacingMergeTree`, và tiêm 5 học viên sai/rỗng email để kiểm chứng `quarantine.quarantine_records` chặn đứng 100% dòng lỗi (5 học viên hợp lệ đi vào `gold.dim_user`, `0` dòng lỗi lọt sang Gold).
- **Bộ kiểm thử cô lập 12 bước (`scripts/verify.py`, project `learning-dw-smoke-20261202001858-efadc0ce`, `5.000` enrollments)**: Đạt toàn bộ 12 bước trong **74,9 giây** (dùng image vừa build), gồm **23** kịch bản sự cố/khôi phục, **15** kiểm tra Dashboard trực tiếp đối khớp Silver, **123** kiểm tra chất lượng Gold fail-closed và bộ unit/integration test ([biên nhận chi tiết](docs/verification/README.md)).

---

## 7. Hướng dẫn cài đặt & Chạy thử cục bộ

### Yêu cầu môi trường

- **Docker Engine** và **Docker Compose v2** (`docker compose`) chạy Linux containers.
- Trên máy host chỉ cần **Python 3.12** nếu chạy `scripts/verify.py` hoặc bộ kiểm tra offline.

### 7.1. Chạy thử nhanh với bộ dữ liệu nhỏ (5.000 enrollments)

```sh
docker compose up -d --wait postgres clickhouse
docker compose build runner dashboard
docker compose run --rm -e DW_MIN_SOURCE_ROWS=0 runner python cli.py all --enrollments 5000 --runs 3
docker compose --profile demo up -d --wait dashboard
```

> Nếu sau đó chạy lại `pipeline` trên bộ dữ liệu nhỏ này, nhớ đặt `DW_MIN_SOURCE_ROWS=0` trong file `.env` (mặc định ngưỡng `5000000` dòng giúp bảo vệ tập dữ liệu đầy đủ).

### 7.2. Chạy toàn bộ hệ thống với dữ liệu đầy đủ (~5,72 triệu dòng)

```sh
# 1. (Tùy chọn) Sao chép .env.example sang .env để chỉnh cổng, mật khẩu hoặc RAM/CPU
cp .env.example .env

# 2. Khởi động PostgreSQL và ClickHouse
docker compose up -d --wait postgres clickhouse

# 3. Build image cho runner và Streamlit dashboard
docker compose build runner dashboard

# 4. Khởi tạo DB, sinh 500.000 lượt ghi danh (5.722.103 dòng nguồn),
#    chạy Full ETL, kiểm tra 123 tiêu chí, xuất 10 báo cáo CSV và chạy benchmark Q1-Q7
docker compose run --rm runner python cli.py all

# 5. Mở Streamlit Dashboard tại http://localhost:8501
docker compose --profile demo up -d --wait dashboard
```

### 7.3. Nạp tăng dần, kiểm tra sức khỏe & chạy kiểm thử tự động

```sh
# Sinh thêm thay đổi thêm/sửa/xóa trên OLTP rồi chạy nạp tăng dần
docker compose run --rm runner python -m demo.seed_incremental
docker compose run --rm runner python cli.py pipeline --mode incremental

# Kiểm tra kết nối, phân quyền, trạng thái công bố và số dòng đang nằm trong Quarantine
docker compose run --rm runner python cli.py doctor

# Xuất lại 10 báo cáo CSV hoặc chạy lại benchmark PostgreSQL vs ClickHouse
docker compose run --rm runner python cli.py reports
docker compose run --rm runner python cli.py benchmark --runs 5 --warmups 2

# Chạy kiểm thử toàn hệ thống 12 bước trên cụm Docker cô lập (Windows: scripts\verify.ps1)
python scripts/verify.py

# Kiểm tra lint/format (Ruff) và toàn bộ unit test offline
python -m pip install -r requirements.lock.txt -r demo/requirements.lock.txt -r requirements-dev.txt
python scripts/check.py --fail-on-skip

# Dừng container nhưng giữ lại volume dữ liệu
docker compose --profile demo stop
```

---

## 8. Truy vấn trực tiếp PostgreSQL & ClickHouse Play

### PostgreSQL (`learning_oltp` & `dwh_staging`)

```sh
# Vào database nguồn OLTP
docker compose exec -it postgres psql -U learning -d learning_oltp
```

```sql
\dt oltp.*
SELECT count(*) FROM oltp.enrollments;
SELECT count(*) FROM oltp.lesson_completions;
\q
```

```sh
# Vào database trung chuyển (staging, silver, quarantine)
docker compose exec -it postgres psql -U learning_stage -d dwh_staging
```

```sql
\dt staging.*
\dt silver.*
SELECT table_name, last_processed_time, last_processed_id
FROM staging.etl_watermarks ORDER BY table_name;
SELECT table_name, source_id, error_code, rejection_reason
FROM quarantine.quarantine_records LIMIT 10;
\q
```

### ClickHouse Gold (`clickhouse-client` & ClickHouse Play)

- **Giao diện Web ClickHouse Play**: [`http://localhost:58123/play`](http://localhost:58123/play) (tài khoản mặc định: user `learning`, mật khẩu `local_learning_demo`).
- **Dòng lệnh trong container**:

```sh
docker compose exec -it clickhouse clickhouse-client -u learning --password local_learning_demo -d gold
```

```sql
SHOW TABLES;

-- Kiểm tra lịch sử SCD Type 2 của học viên user_id = 5
SELECT user_sk, user_id, city, valid_from, valid_to, is_current
FROM dim_user WHERE user_id = 5 ORDER BY valid_from;

-- Chạy thử Q1: Doanh thu thuần theo năm, tháng
SELECT d.year, d.month, count(*) AS payments, sum(f.net_vnd) AS net_vnd
FROM fact_payments f JOIN dim_date d ON f.date_sk = d.date_sk
GROUP BY d.year, d.month ORDER BY d.year, d.month;

-- Chạy thử Q5: CUBE Năm x Danh mục
SELECT d.year, CAST(c.category AS String) AS category, sum(f.net_vnd) AS net_vnd, count(*) AS transactions
FROM fact_payments f
JOIN dim_date d ON f.date_sk = d.date_sk
JOIN dim_course c ON f.course_sk = c.course_sk
GROUP BY CUBE(d.year, CAST(c.category AS String))
ORDER BY d.year, category;

-- Chạy thử Q7: Quét bảng hoàn thành bài học & đếm học viên duy nhất
SELECT c.category, count(*) AS completed_lessons,
       round(sum(f.time_spent_seconds) / 3600.0, 1) AS total_study_hours,
       count(DISTINCT u.user_id) AS distinct_learners
FROM fact_lesson_completions f
JOIN dim_course c ON f.course_sk = c.course_sk
JOIN dim_user u ON f.user_sk = u.user_sk
GROUP BY c.category ORDER BY c.category;
```

---

## 9. Cấu trúc mã nguồn

```text
.
├── cli.py                       # Cổng chạy lệnh chính: setup, generate, pipeline, validate, reports, benchmark, doctor, all
├── docker-compose.yml           # 4 dịch vụ: postgres, clickhouse, runner, dashboard (profile: demo)
├── Dockerfile                   # Image Python 3.12 cho runner và dashboard
├── .env.example                 # Mẫu biến môi trường (cổng, mật khẩu demo, giới hạn CPU/RAM)
├── pyproject.toml               # Cấu hình Ruff kiểm tra mã nguồn
├── requirements*.txt            # Thư viện Python khóa phiên bản (runner + dev)
├── SECURITY.md                  # Lưu ý bảo mật và giới hạn triển khai cục bộ
├── CONTRIBUTING.md              # Hướng dẫn đóng góp và chạy kiểm tra
├── README.md / README.vi.md     # Tài liệu tổng quan song ngữ (Tiếng Anh / Tiếng Việt)
├── .github/workflows/smoke.yml  # CI: kiểm tra tĩnh + kiểm thử tích hợp trên volume mới
├── .streamlit/config.toml       # Cấu hình giao diện và máy chủ Streamlit
│
├── oltp/                        # Schema nguồn 3NF, trigger nhật ký thay đổi và bộ sinh dữ liệu giả lập
├── etl/                         # Bootstrap, schema guard, validator, watermark, staging, Gold transform, gate 123 kiểm tra, recovery, doctor
├── dw/ddl/                      # SQL DDL cho staging/silver/quarantine/control, ClickHouse Gold và materialized views
├── analytics/                   # 10 truy vấn báo cáo R01-R10 và xuất CSV kèm manifest SHA-256
├── benchmark/                   # Schema đối chứng PostgreSQL, 7 cặp SQL Q1-Q7, kiểm khớp và xuất kết quả đo
├── demo/                        # Streamlit Dashboard 6 trang, biểu đồ, truy vấn Gold, CSS và script sinh dữ liệu tăng dần
├── docker/                      # Script khởi tạo DB PostgreSQL và cấu hình ClickHouse
├── scripts/                     # Script chạy Ruff + unit test và bộ kiểm thử Docker cô lập 12 bước
├── tests/                       # Unit test, test DB tích hợp, kịch bản giả lập sự cố và đối khớp Dashboard
└── docs/                        # Thư mục tài liệu: kiến trúc, ánh xạ, từ điển dữ liệu, chất lượng, runbook, hình ảnh và biên nhận
```

---

## 10. Phạm vi, Giới hạn & Tài liệu chi tiết

- **Phạm vi dữ liệu giả lập**: Lịch thời gian cố định trong giai đoạn `2022–2024` ở độ chính xác từng giây, đơn vị tiền tệ là `VND` nguyên, múi giờ `UTC`.
- **Giới hạn bảo mật bản demo cục bộ**: Các cổng chỉ mở trên `127.0.0.1`, Dashboard chưa bật xác thực người dùng và dùng chung tài khoản ClickHouse với ETL. Đọc kỹ [SECURITY.md](SECURITY.md) trước khi triển khai lên mạng.
- **Phân tách giao dịch & sao lưu**: Hoán đổi bảng dùng `EXCHANGE TABLES` nguyên tử trên từng bảng kết hợp Advisory Lock của PostgreSQL, không phải giao dịch phân tán hai pha giữa hai hệ quản trị. Kiểm thử khôi phục bản sao lưu và chịu tải đa người dùng production nằm ngoài phạm vi hiện tại.

Xem danh mục đầy đủ tại [docs/README.md](docs/README.md), [Kiến trúc](docs/architecture.md), [Chất lượng dữ liệu & Quarantine](docs/data_quality.md), [Sổ tay vận hành](docs/runbook.md) hoặc [Bằng chứng kiểm thử](docs/verification/README.md).
