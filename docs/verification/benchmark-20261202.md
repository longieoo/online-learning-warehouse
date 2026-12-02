# Benchmark — measured results (02 December 2026 · 5.72M source rows)

Pipeline: `0ecac94d4dce4adeaa5026a2c3b0408e`. Benchmark: `36afafe20c614a6cba34eaaf04b6a259`.
1 untimed parity query, 2 warm-ups, and 5 alternating measured runs per engine/query (`use_query_cache = 0`).

All **11 mirrored Gold tables** (`dim_course`: 1,000; `dim_date`: 1,097; `dim_instructor`: 100; `dim_lesson`: 10,000; `dim_payment_method`: 3; `dim_quiz`: 1,000; `dim_user`: 60,000; `fact_enrollments`: 500,000; `fact_payments`: 500,000; `fact_quiz_attempts`: 1,000,000; `fact_lesson_completions`: 3,600,000) matched 100% on full-row SHA-256 hashes, and all 7 query outputs matched as multisets. Timings include client execute + fetch.

| Query | Result rows | PostgreSQL median (ms) | ClickHouse median (ms) | PG / CH |
|---|---:|---:|---:|---:|
| `Q1_monthly_revenue` | 35 | 47.681 | 11.147 | **4.28x** |
| `Q2_slice_category` | 5 | 10.754 | 8.263 | **1.30x** |
| `Q3_four_dimensions` | 45 | 107.354 | 44.367 | **2.42x** |
| `Q4_window_running_total` | 35 | 40.340 | 11.709 | **3.45x** |
| `Q5_cube` | 24 | 219.785 | 21.311 | **10.31x** |
| `Q6_drill_across` | 1,000 | 61.896 | 14.200 | **4.36x** |
| `Q7_learning_full_scan` | 5 | 5,203.313 | 145.043 | **35.87x** |

## Storage footprint (11 mirrored tables)

- **PostgreSQL (`pg_total_relation_size`, including indexes)**: `1,033,199,616` bytes (**985.34 MiB**)
- **ClickHouse (active parts on disk, compressed)**: `155,709,249` bytes (**148.50 MiB**)
- **ClickHouse (uncompressed column bytes)**: `408,634,008` bytes (**389.70 MiB**)

## Configuration & limitations

- PostgreSQL 16.6 (`4` CPU quota, `2 GiB` memory limit, `shared_buffers = 256MB`, `work_mem = 32MB`, `max_parallel_workers_per_gather = 3`)
- ClickHouse 24.8.14.39 (`4` CPU quota, `3 GiB` memory limit)
- Single Docker host; no cold-cache flush between runs
- Equal CPU quotas do not isolate engine CPU scheduling on a shared host
- Memory budgets differ (`2 GiB` vs `3 GiB`); not an equal-memory isolation test
- Network/client latency included; query CPU, peak query memory, and disk I/O are not measured
- Synthetic dataset (`seed = 2024`, `2022-01-01` to `2024-12-31`); cannot generalize directly to production traffic
