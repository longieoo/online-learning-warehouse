# Online Learning Warehouse

[![Warehouse checks](https://github.com/longieoo/online-learning-warehouse/actions/workflows/smoke.yml/badge.svg)](https://github.com/longieoo/online-learning-warehouse/actions/workflows/smoke.yml)

> [Phiên bản tiếng Việt (README.vi.md)](README.vi.md)

A **PostgreSQL-to-ClickHouse** analytical data warehouse for an online learning (*E-Learning*) platform, engineered with transactional incremental ingestion, historical learner attribution (**SCD Type 2** + `ASOF JOIN`), a **123-check fail-closed quality gate**, recoverable table publication, equivalent cross-engine SQL benchmarking, and a **6-page Streamlit dashboard**.

Originally built as a Data Warehouse engineering project (`DAE1408`, PTIT) and hardened into a fully reproducible portfolio codebase, the entire stack runs locally on Docker using deterministic synthetic data (~5.72 million source rows across 2022–2024 in the full configuration) with no real learner records.

![Revenue and enrollment overview on Streamlit Dashboard](docs/images/dashboard-overview.jpg)

---

## Table of Contents

1. [Engineering Focus & Reliability Guarantees](#1-engineering-focus--reliability-guarantees)
2. [System Architecture & Data Flow](#2-system-architecture--data-flow)
3. [Multidimensional Modeling (Galaxy Schema & SCD Type 2)](#3-multidimensional-modeling-galaxy-schema--scd-type-2)
4. [Fault Tolerance, Data Quality & Crash Recovery](#4-fault-tolerance-data-quality--crash-recovery)
5. [Analytics, SQL Reports & Streamlit Dashboard](#5-analytics-sql-reports--streamlit-dashboard)
6. [Performance Benchmark (ClickHouse vs PostgreSQL) & Verification Evidence](#6-performance-benchmark-clickhouse-vs-postgresql--verification-evidence)
7. [Quickstart & Local Workflow](#7-quickstart--local-workflow)
8. [Direct Database Exploration (`psql` & ClickHouse Play)](#8-direct-database-exploration-psql--clickhouse-play)
9. [Repository Structure](#9-repository-structure)
10. [Scope, Limitations & Documentation](#10-scope-limitations--documentation)

---

## 1. Engineering Focus & Reliability Guarantees

Moving rows from OLTP to an analytical store is only the starting point. The central engineering focus of this repository is **pipeline correctness under failure, replay, and schema drift**:

- **Zero silent data loss (`quarantine.quarantine_records`)**: Incoming rows that fail schema or domain validation are isolated with their error code, rejection reason, and raw JSON payload. Clean rows in the same batch continue normally; invalid updates preserve the last clean Silver record instead of corrupting warehouse history.
- **Transactional incremental completeness (`oltp.change_journal` + safe XID boundary)**: Source triggers capture inserts, updates, and deletes in the same transaction as business writes. Incremental extraction reads strictly below `pg_snapshot_xmin(pg_current_snapshot())`, preventing long-running open transactions from being skipped when later transactions commit first.
- **Atomic candidate validation & recoverable publication (`gold_build` → `gold`)**: Every build constructs a full candidate database (`gold_build`), enforces **123 automated validation checks** (row counts, key uniqueness, referential integrity, SCD2 interval continuity, zero-error VND money reconciliation, and all-column content fingerprints), persists a durable UUID swap plan in PostgreSQL, and only then exchanges tables into `gold`.
- **Correct multi-grain analytical modeling (Galaxy Schema)**: Four independent fact tables prevent revenue double-counting across enrollments, payments, lesson completions, and quiz attempts while sharing seven conformed dimensions.

---

## 2. System Architecture & Data Flow

The stack runs on Docker Compose with **PostgreSQL 16.6**, **ClickHouse 24.8.14.39**, a Python 3.12 **runner** container for ETL/reports/benchmarking, and an optional **Streamlit** dashboard container.

| Layer | Storage Location | Responsibility |
|---|---|---|
| **Operational Source (OLTP)** | PostgreSQL `learning_oltp.oltp` | 11 normalized 3NF tables plus transactional `oltp.change_journal` triggers |
| **Quarantine** | PostgreSQL `dwh_staging.quarantine` | Rejected payloads with machine-readable error codes, reasons, and resolution state |
| **Cleaned Staging (Silver)** | PostgreSQL `dwh_staging.silver` | Type-normalized, deduplicated, rule-validated current records keyed by source IDs |
| **Control & Watermarks** | PostgreSQL `dwh_staging.staging` | Safe XID checkpoints, per-key revision tombstones, pending deltas, run history, and swap plans |
| **Candidate Build** | ClickHouse `gold_build` | Isolated staging warehouse where all 123 quality checks must pass before swap |
| **Serving Warehouse (Gold)** | ClickHouse `gold` | 4 Facts, 7 Conformed Dimensions, 2 summary tables, and materialized view feeds |
| **Benchmark Mirror** | PostgreSQL `dwh_staging.benchmark` | Exact 11-table copy (verified by full-row SHA-256) for fair SQL latency comparison |

![Three-layer architecture and reporting components](docs/images/architecture-layers.png)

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

## 3. Multidimensional Modeling (Galaxy Schema & SCD Type 2)

### 3.1. Galaxy Schema: 4 Facts & 7 Conformed Dimensions

Enrollment, payment, lesson completion, and quiz attempt events operate at incompatible grains (one enrollment maps to one payment, dozens of lessons, and multiple quiz attempts). Separating them into **four independent fact tables** sharing **seven conformed dimensions** avoids fan-out traps and preserves exact arithmetic.

![OLTP to Galaxy Schema mapping](docs/images/oltp-to-gold-mapping.png)

![Galaxy Schema with four facts and seven conformed dimensions](docs/images/galaxy-schema.png)

| Fact Table (ClickHouse) | One Row Represents | Linked Dimensions | Key Measures |
|---|---|---|---|
| `fact_enrollments` (`ReplacingMergeTree`) | 1 enrollment (consolidated to latest state) | User, Course, Instructor, Enrolled & Completed Dates | `lessons_completed`, `is_completed` |
| `fact_payments` (`MergeTree`) | 1 payment transaction | User, Course, Instructor, Payment Method, Paid Date | `original_vnd`, `discount_vnd`, `charged_vnd`, `refunded`, `net_vnd` |
| `fact_lesson_completions` (`MergeTree`) | 1 completed lesson | User, Course, Lesson, Completed Date | `time_spent_seconds` |
| `fact_quiz_attempts` (`MergeTree`) | 1 quiz submission | User, Course, Quiz, Attempted Date | `attempt_number`, `correct_count`, `total_questions`, `is_passed` (≥70%) |

![Scale of the four fact tables in the full 5.72M-row snapshot](docs/images/fact-scale.png)

### 3.2. Fact-to-Fact Drill-Across

Cross-process queries (such as comparing net revenue from `fact_payments` against enrollment/completion counts from `fact_enrollments`) aggregate each fact independently to the shared `(course_sk, date_sk)` grain before joining, ensuring zero row multiplication:

![Fact-to-Fact Drill-Across pattern](docs/images/drill-across.png)

### 3.3. Historical Learner Attribution (SCD Type 2 + `ASOF JOIN`) & `ReplacingMergeTree`

- **SCD Type 2 with `ASOF JOIN`**: `dim_user` stores each learner's tier and city history across half-open intervals `[valid_from, valid_to)` (`2100-01-01` sentinel for current rows). Fact loads use ClickHouse `ASOF LEFT JOIN` on event timestamp so historical revenue and learning activity remain attributed to the learner's profile at the time of the event. Distinct people are always counted via natural `user_id`, never `user_sk`.

![SCD Type 2 learner attribution with ASOF JOIN](docs/images/scd2-asof-join.png)

- **Accumulating enrollment snapshots with `ReplacingMergeTree`**: Enrollment progress updates append newer versions to `fact_enrollments` (`ReplacingMergeTree(dw_updated_at)`), avoiding slow row-level mutations in columnar storage while consolidating to the latest state via `FINAL` / merge.

![ReplacingMergeTree enrollment consolidation](docs/images/replacing-mergetree.png)

---

## 4. Fault Tolerance, Data Quality & Crash Recovery

1. **Advisory Lock Concurrency Control (`etl/common.py`)**:  
   Writers acquire an exclusive PostgreSQL advisory lock; report exports and dashboard queries acquire a shared lock. Concurrent writes abort immediately, readers never observe half-swapped tables, and crashed processes automatically release their session lock.

   ![Advisory lock coordination](docs/images/advisory-lock.png)

2. **Safe-XID Incremental Watermark (`oltp/change_journal.sql`, `etl/stage.py`, `etl/watermark.py`)**:  
   Rather than relying solely on `updated_at` timestamps (which miss late-committing earlier transactions), incremental ingestion gates on `pg_snapshot_xmin(pg_current_snapshot())`, tracks per-key revisions, and stores durable delete tombstones so replaying older journal entries cannot resurrect deleted rows.

   ![Late-commit safe XID boundary](docs/images/late-commit-watermark.png)

3. **Schema Guard & Quarantine (`etl/schema_guard.py`, `etl/validator.py`, `etl/stage.py`)**:  
   Additive non-contract source columns are ignored safely; missing required columns or incompatible types fail closed before build. Row-level violations (`ERR_INVALID_EMAIL`, `ERR_NEGATIVE_AMOUNT`, `ERR_INVALID_AMOUNT`, `ERR_INVALID_SCORE`, `ERR_TIME_INCONSISTENCY`, etc.) are routed to `quarantine.quarantine_records` while preserving clean records and auto-resolving when fixed upstream. See [Data Quality & Quarantine](docs/data_quality.md).

   ![Quarantine isolation and automatic resolution flow](docs/images/quarantine-flow.png)

4. **123-Check Gate, All-Column Fingerprints & Durable Crash Recovery (`etl/validate.py`, `etl/load_clickhouse.py`)**:  
   Before swapping `gold_build` into `gold`, every build must pass 123 automated checks (including 0-VND reconciliation against `silver.payments` and all-column content fingerprints). Empty incremental runs re-verify live Gold fingerprints before reusing existing partitions. A durable swap plan persisted in PostgreSQL allows automatic recovery if interrupted mid-exchange.

   ![Crash recovery after interrupted table exchange](docs/images/crash-recovery-flow.png)

---

## 5. Analytics, SQL Reports & Streamlit Dashboard

### 5.1. Seven Analytical Benchmark Queries (`benchmark/sql/`)

| ID | Query Name | Analytical Pattern | Business Question Answered |
| :---: | :--- | :--- | :--- |
| **Q1** | `Q1_monthly_revenue` | Time rollup | Monthly payment count and net revenue across 2022–2024 |
| **Q2** | `Q2_slice_category` | Selective slice & filter | Net revenue and refunds in Q1 2024 for `Beginner` and `Intermediate` courses |
| **Q3** | `Q3_four_dimensions` | 4-way star join | Net revenue by year, category, instructor expertise, and payment method |
| **Q4** | `Q4_window_running_total` | Window function | Cumulative monthly net revenue within each year |
| **Q5** | `Q5_cube` | Multidimensional `CUBE` | All subtotals and grand total across `year` × `category` |
| **Q6** | `Q6_drill_across` | Fact-to-fact drill-across | Side-by-side net revenue (`fact_payments`) and enrollments/completions (`fact_enrollments`) |
| **Q7** | `Q7_learning_full_scan` | Full fact scan + `COUNT(DISTINCT)` | Total completed lessons, study hours, and distinct learners (`user_id`) per category |

### 5.2. Automated CSV Report Bundle (`analytics/queries.sql`, `analytics/reports.py`)

Running `cli.py reports` exports a complete, SHA-256-hashed 10-report bundle (`R01_revenue_rollup` through `R10_learning_time`) into `artifacts/reports/<export_id>/` with an atomic `manifest.json`.

### 5.3. Six-Page Streamlit Dashboard (`demo/app.py`)

Served at `http://localhost:8501` across **Overview**, **Finance**, **Learning**, **Quizzes**, **Markets**, and **Quality & operations**, featuring period/category filters, prior-period deltas, quiz search, safe CSV exports (formula-injection neutralized), live quarantine visibility, and responsive desktop/mobile layouts.

![Assessment performance and quiz search on Streamlit Dashboard](docs/images/dashboard-quizzes.jpg)

![Quality & operations status page on Streamlit Dashboard](docs/images/dashboard-operations.jpg)

---

## 6. Performance Benchmark (ClickHouse vs PostgreSQL) & Verification Evidence

> **Scope distinction:** The repository separates the **full-scale 5.72M-row execution** (02 Dec 2026) from the **isolated 5,000-enrollment smoke verifier** (`scripts/verify.py`), while retaining the older Nov 2026 baseline in [docs/verification/README.md](docs/verification/README.md).

### 6.1. Full-Scale 5.72M-Row Benchmark (02 Dec 2026)

Measured over **11 mirrored Gold tables** (`dim_course`, `dim_date`, `dim_instructor`, `dim_lesson`, `dim_payment_method`, `dim_quiz`, `dim_user`, `fact_enrollments`, `fact_payments`, `fact_lesson_completions`, `fact_quiz_attempts`) with verified identical full-row SHA-256 hashes and multiset-identical query results (`2` warm-ups + `5` alternating measured runs per engine on a single Docker host; PostgreSQL `2 GiB` RAM vs ClickHouse `3 GiB` RAM, `4` CPU quota, no OS cache flush — full protocol and limitations in [docs/verification/benchmark-20261202.md](docs/verification/benchmark-20261202.md)):

| Query | PostgreSQL median (ms) | ClickHouse median (ms) | PG / CH Ratio |
|---|---:|---:|---:|
| `Q1_monthly_revenue` | 47.681 | 11.147 | **4.28x** |
| `Q2_slice_category` | 10.754 | 8.263 | **1.30x** |
| `Q3_four_dimensions` | 107.354 | 44.367 | **2.42x** |
| `Q4_window_running_total` | 40.340 | 11.709 | **3.45x** |
| `Q5_cube` | 219.785 | 21.311 | **10.31x** |
| `Q6_drill_across` | 61.896 | 14.200 | **4.36x** |
| `Q7_learning_full_scan` | 5,203.313 | 145.043 | **35.87x** |

Across those 11 mirrored tables, PostgreSQL uses **985.34 MiB** (including indexes) while ClickHouse active parts occupy **148.50 MiB** on disk (**389.70 MiB** uncompressed columns).

![Median latency comparison Q1 to Q6](docs/images/bench-q1-q6.png)

![Median latency comparison Q7 full scan](docs/images/bench-q7.png)

![PG/CH median speedup ratio across Q1 to Q7](docs/images/bench-speedup.png)

![Storage footprint comparison under documented boundaries](docs/images/bench-storage.png)

### 6.2. Live Operational Tests & Isolated 12-Step Verification (02 Dec 2026)

- **Live 5.72M-row operational validation**: Verified `+10,000` incremental `quiz_attempts` delta ingestion, `ReplacingMergeTree` update consolidation without duplicates, and Quarantine isolation (`5` invalid-email users isolated in `quarantine.quarantine_records` while `5` valid new users loaded cleanly into `gold.dim_user` and `0` dirty rows leaked).
- **Isolated 12-step Docker verifier (`scripts/verify.py`, project `learning-dw-smoke-20261202001858-efadc0ce`, `5,000` enrollments)**: Passed all 12 steps in **74.9 s** (reusing freshly built images), covering **23** deliberate failure/recovery scenarios, **15** live dashboard/Silver reconciliation checks, **123** fail-closed Gold quality checks, and full unit/integration suites ([receipts](docs/verification/README.md)).

---

## 7. Quickstart & Local Workflow

### Prerequisites

- **Docker Engine** & **Docker Compose v2** (`docker compose`) with Linux containers.
- Host **Python 3.12** (only required if running `scripts/verify.py` or local offline checks outside containers).

### 7.1. Fast Smoke Run (5,000 Enrollments)

```sh
docker compose up -d --wait postgres clickhouse
docker compose build runner dashboard
docker compose run --rm -e DW_MIN_SOURCE_ROWS=0 runner python cli.py all --enrollments 5000 --runs 3
docker compose --profile demo up -d --wait dashboard
```

> If you run `pipeline` again on this small fixture, set `DW_MIN_SOURCE_ROWS=0` in `.env` (the default `5000000` floor protects full-scale datasets from accidental truncation).

### 7.2. Full-Scale Run (~5.72M Source Rows)

```sh
# 1. Optional: copy .env.example to .env to customize ports, credentials, or CPU/RAM limits
cp .env.example .env

# 2. Start PostgreSQL and ClickHouse
docker compose up -d --wait postgres clickhouse

# 3. Build runner and Streamlit dashboard images
docker compose build runner dashboard

# 4. Initialize schemas/roles, generate 500,000 enrollments (5,722,103 source rows),
#    run Full ETL, pass 123 quality checks, export 10 CSV reports, and run Q1-Q7 benchmark
docker compose run --rm runner python cli.py all

# 5. Start the Streamlit dashboard at http://localhost:8501
docker compose --profile demo up -d --wait dashboard
```

### 7.3. Incremental Updates, Health Checks & Verification

```sh
# Inject synthetic source inserts/updates/deletes, then run incremental ETL
docker compose run --rm runner python -m demo.seed_incremental
docker compose run --rm runner python cli.py pipeline --mode incremental

# Inspect connectivity, role boundaries, publication status, and open quarantine
docker compose run --rm runner python cli.py doctor

# Re-export 10 CSV reports or rerun the ClickHouse vs PostgreSQL benchmark
docker compose run --rm runner python cli.py reports
docker compose run --rm runner python cli.py benchmark --runs 5 --warmups 2

# Run the isolated 12-step end-to-end Docker verifier (Windows: scripts\verify.ps1)
python scripts/verify.py

# Run Ruff lint/format + strict offline unit tests
python -m pip install -r requirements.lock.txt -r demo/requirements.lock.txt -r requirements-dev.txt
python scripts/check.py --fail-on-skip

# Stop containers while preserving database volumes
docker compose --profile demo stop
```

---

## 8. Direct Database Exploration (`psql` & ClickHouse Play)

### PostgreSQL (`learning_oltp` & `dwh_staging`)

```sh
# Source OLTP database
docker compose exec -it postgres psql -U learning -d learning_oltp
```

```sql
\dt oltp.*
SELECT count(*) FROM oltp.enrollments;
SELECT count(*) FROM oltp.lesson_completions;
\q
```

```sh
# Staging, Silver, and Quarantine database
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

- **ClickHouse Play Web UI**: [`http://localhost:58123/play`](http://localhost:58123/play) (default demo login: user `learning`, password `local_learning_demo`).
- **Interactive CLI**:

```sh
docker compose exec -it clickhouse clickhouse-client -u learning --password local_learning_demo -d gold
```

```sql
SHOW TABLES;

-- Inspect SCD Type 2 history for learner user_id = 5
SELECT user_sk, user_id, city, valid_from, valid_to, is_current
FROM dim_user WHERE user_id = 5 ORDER BY valid_from;

-- Sample Q1: monthly net revenue
SELECT d.year, d.month, count(*) AS payments, sum(f.net_vnd) AS net_vnd
FROM fact_payments f JOIN dim_date d ON f.date_sk = d.date_sk
GROUP BY d.year, d.month ORDER BY d.year, d.month;

-- Sample Q5: CUBE Year x Category
SELECT d.year, CAST(c.category AS String) AS category, sum(f.net_vnd) AS net_vnd, count(*) AS transactions
FROM fact_payments f
JOIN dim_date d ON f.date_sk = d.date_sk
JOIN dim_course c ON f.course_sk = c.course_sk
GROUP BY CUBE(d.year, CAST(c.category AS String))
ORDER BY d.year, category;

-- Sample Q7: full scan on lesson completions + distinct learners
SELECT c.category, count(*) AS completed_lessons,
       round(sum(f.time_spent_seconds) / 3600.0, 1) AS total_study_hours,
       count(DISTINCT u.user_id) AS distinct_learners
FROM fact_lesson_completions f
JOIN dim_course c ON f.course_sk = c.course_sk
JOIN dim_user u ON f.user_sk = u.user_sk
GROUP BY c.category ORDER BY c.category;
```

---

## 9. Repository Structure

```text
.
├── cli.py                       # Main CLI entrypoint: setup, generate, pipeline, validate, reports, benchmark, doctor, all
├── docker-compose.yml           # 4 services: postgres, clickhouse, runner, dashboard (profile: demo)
├── Dockerfile                   # Python 3.12 image for runner and dashboard
├── .env.example                 # Template for ports, local demo passwords, and CPU/RAM limits
├── pyproject.toml               # Ruff lint & formatting configuration
├── requirements*.txt            # Pinned Python dependencies (runner + dev)
├── SECURITY.md                  # Local-only boundaries and credential guidelines
├── CONTRIBUTING.md              # Contributor workflow and check commands
├── README.md / README.vi.md     # Bilingual technical documentation (English / Vietnamese)
├── .github/workflows/smoke.yml  # CI: static lint/unit checks + fresh-volume Docker integration job
├── .streamlit/config.toml       # Streamlit theme and server configuration
│
├── oltp/                        # Source OLTP schema, change-journal triggers, and deterministic data generator
├── etl/                         # Bootstrap, schema guard, validator, watermark, staging, Gold transform, 123-check gate, recovery, doctor
├── dw/ddl/                      # SQL DDL for staging/silver/quarantine/control, ClickHouse Gold, and materialized views
├── analytics/                   # 10 analytical SQL reports (R01-R10) and SHA-256 manifest exporter
├── benchmark/                   # PostgreSQL mirror DDL, 7 equivalent SQL query pairs (Q1-Q7), parity check & evidence publisher
├── demo/                        # 6-page English Streamlit dashboard, charts, data access, CSS, and incremental seeder
├── docker/                      # PostgreSQL initialization script and ClickHouse configuration
├── scripts/                     # Ruff + unittest check runner and isolated 12-step Docker verifier
├── tests/                       # Unit, database integration, fault-injection scenarios, and live UI reconciliation tests
└── docs/                        # Documentation hub, architecture, mapping, data dictionary, data quality, runbook, images, and evidence
```

---

## 10. Scope, Limitations & Documentation

- **Fixed synthetic scope**: Event calendar spans `2022–2024` at second precision, amounts use integer `VND`, timestamps use `UTC`, and all data is synthetic.
- **Local demo security boundaries**: Host ports bind to `127.0.0.1`, dashboard authentication is not enabled, and ETL/dashboard share the local ClickHouse demo user. Review [SECURITY.md](SECURITY.md) before any non-local deployment.
- **Single-host concurrency & backups**: Publication uses per-table atomic `EXCHANGE TABLES` coordinated by PostgreSQL advisory locks, not a cross-engine distributed transaction. Backup/restore qualification and production multi-user load testing remain outside scope.

Start exploring the detailed docs at [docs/README.md](docs/README.md), [Architecture](docs/architecture.md), [Data Quality & Quarantine](docs/data_quality.md), [Runbook](docs/runbook.md), or [Verification Records](docs/verification/README.md).
