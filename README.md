# Online Learning Warehouse

[![Warehouse checks](https://github.com/longieoo/online-learning-warehouse/actions/workflows/smoke.yml/badge.svg)](https://github.com/longieoo/online-learning-warehouse/actions/workflows/smoke.yml)
[![Security checks](https://github.com/longieoo/online-learning-warehouse/actions/workflows/security.yml/badge.svg)](https://github.com/longieoo/online-learning-warehouse/actions/workflows/security.yml)
[![Streamlit Live Demo](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://online-learning-warehouse.streamlit.app/)

**Live Interactive Demo:** [online-learning-warehouse.streamlit.app](https://online-learning-warehouse.streamlit.app/) *(DuckDB over committed Parquet snapshot — no setup required)*

**PostgreSQL 16 · ClickHouse 24.8 · DuckDB 2.0 · Python 3.12 · Streamlit · Docker Compose**

An end-to-end **PostgreSQL-to-ClickHouse** analytical data warehouse for online learning platforms, built to demonstrate transactional incremental ingestion (`Safe-XID`), historical learner attribution (**SCD Type 2** + `ASOF JOIN`), a **123-check fail-closed quality gate**, recoverable table publication, cross-engine SQL benchmarking, real-world **OULAD (10.65M VLE interactions)** cohort analytics, and a **7-page Streamlit analytics workspace** with a **$0 dual backend** (`DW_BACKEND=clickhouse|parquet`).

![Overview dashboard](docs/images/dashboard-overview.jpg)

## Key Engineering Highlights

- **Galaxy Schema across incompatible grains**: Separates four synthetic fact tables (`fact_enrollments`, `fact_payments`, `fact_lesson_completions`, `fact_quiz_attempts`) sharing seven conformed dimensions (`dim_user`, `dim_course`, `dim_instructor`, `dim_lesson`, `dim_quiz`, `dim_payment_method`, `dim_date`), avoiding fan-out revenue duplication via aggregate-before-join drill-across queries.
- **Historical attribution & accumulating snapshots**: Tracks learner profile history in `dim_user` (SCD Type 2 half-open `[valid_from, valid_to)` intervals) matched at event time via ClickHouse `ASOF LEFT JOIN`, while consolidating enrollment progress updates with `ReplacingMergeTree(updated_at)`.
- **Transactional incremental ETL (`Safe-XID`)**: Captures source inserts, updates, and deletes in `oltp.change_journal` via triggers, gates extraction below `pg_snapshot_xmin(pg_current_snapshot())` so late-committing transactions are never skipped, and maintains durable tombstones against stale replay.
- **Schema Guard, Quarantine & 123-check quality gate**: Ignores additive non-contract columns, stops on breaking schema drift, isolates invalid rows in `quarantine.quarantine_records` (retaining the last clean Silver row on invalid updates and auto-resolving on upstream fix), and enforces 123 automated checks (including 0-VND revenue reconciliation and all-column content fingerprints) on `gold_build` before publication.
- **Recoverable publication & concurrency safety**: Coordinates writers and readers via PostgreSQL advisory locks, persists UUID swap plans in `staging.pipeline_runs` prior to `EXCHANGE TABLES` for crash recovery, and validates empty incremental runs against live Gold fingerprints.
- **Dual `$0` Dashboard Backend (`DW_BACKEND=clickhouse|parquet`)**: Runs live against local ClickHouse Gold + PostgreSQL control tables, or offline/on **Streamlit Community Cloud** via DuckDB over a committed **4.38 MiB** Parquet snapshot (`demo/cloud_app.py`) with a visible snapshot banner.

## Real-World Insights: OULAD (10.65M Interactions, CC BY 4.0)

While the deterministic synthetic OLTP source demonstrates CDC triggers, quarantine, and crash recovery, `python cli.py oulad` ingests the real anonymized **Open University Learning Analytics Dataset (OULAD)** (**32,593** module registrations, **173,912** assessment submissions, and **10,655,280** VLE interaction rows / **39,605,099** clicks) into PostgreSQL Silver → ClickHouse `gold_oulad`, validated by **25 fail-closed checks** including exact click conservation ([oulad-quality.json](docs/verification/oulad-quality.json)):

- **Early engagement predicts dropout**: Learners with **0 VLE clicks in weeks 1–4** withdraw at **79.88%** (`4.93%` completion) vs **13.56%** (`72.83%` completion) in the top quartile (**5.89x** separation).
- **The 7-day lateness cliff**: Submissions **>7 days late** nearly triple fail-cohort share vs early submissions (**29.84% vs 11.58%**) and drop weighted average score by **15.8 points** (`78.25 -> 62.46`).
- **Highest-risk courses**: Module **CCC** combines **44.54%** withdrawal with **66.30%** late submissions; **GGG** has low withdrawal (**11.52%**) but the highest failure rate (**28.73%**).
- **Optimal intervention window (Weeks 2–3)**: Week 2–3 advisor outreach to bottom-quartile VLE learners targets **1.56x–1.62x** relative withdrawal risk while **54.0%–56.1%** of all eventual dropouts remain enrolled and reachable.

See [OULAD Business Insights & Recommendations](docs/oulad_insights.md) for full methodology, caveats, and CC BY 4.0 attribution.

## Architecture

```mermaid
flowchart LR
  O[(PostgreSQL OLTP)] --> J[Change Journal Triggers]
  O --> E[Python ETL & Schema Guard]
  J --> E
  R[(OULAD 10.65M CSVs)] --> OS[(PostgreSQL oulad_silver)]
  E --> Q[(Quarantine)]
  E --> S[(PostgreSQL Silver)]
  S --> B[ClickHouse gold_build]
  OS --> OB[ClickHouse gold_oulad_build]
  B --> G{123-Check Gate}
  OB --> OG{25-Check OULAD Gate}
  G -->|pass| P[Recoverable UUID Swap]
  OG -->|pass| PO[Atomic Swap gold_oulad]
  P --> W[(ClickHouse Gold)]
  PO --> WO[(ClickHouse gold_oulad)]
  W --> D[Streamlit Dashboard / Parquet Demo]
  WO --> D
  W --> RPT[10 CSV Reports]
  W --> M[PostgreSQL Benchmark Mirror]
```

| Layer | Location | Purpose |
|---|---|---|
| Operational source | `learning_oltp.oltp` | 11 normalized 3NF tables + transactional change journal |
| Quarantine & Control | `dwh_staging.quarantine`, `staging` | Rejected JSON payloads, Safe-XID checkpoints, tombstones, UUID swap plans |
| Silver | `dwh_staging.silver`, `oulad_silver` | Type-normalized synthetic rows + aggregated weekly OULAD engagement |
| Candidate / Serving | ClickHouse `gold` & `gold_oulad` | 4 synthetic facts, 7 dimensions, 2 MVs + 4 OULAD analytical marts |
| Cloud / Instant Demo | `demo/snapshot/` (`4.38 MiB` Parquet) | 25K-enrollment Gold + OULAD marts queried offline via DuckDB (`DW_BACKEND=parquet`) |
| Comparison mirror | `dwh_staging.benchmark` | 11-table PostgreSQL mirror verified by full-row SHA-256 |

See [Architecture](docs/architecture.md), [Source-to-Target Mapping](docs/mapping.md), and [Data Quality & Quarantine](docs/data_quality.md) for details.

## Benchmark & Verification (5.72M Source Rows)

Measured on **02 December 2026** across 11 mirrored Gold tables (`full-row SHA-256` parity and multiset query output parity verified prior to timing; 2 warm-ups + 5 alternating measured runs per engine on a single Docker host with PostgreSQL 2 GiB RAM, ClickHouse 3 GiB RAM, 4 CPU quota, and no OS cache flush):

| Query | Pattern | PostgreSQL (ms) | ClickHouse (ms) | PG / CH |
|---|---|---:|---:|---:|
| `Q1_monthly_revenue` | Monthly time rollup | 47.681 | 11.147 | **4.28x** |
| `Q2_slice_category` | Selective Q1 filter | 10.754 | 8.263 | **1.30x** |
| `Q3_four_dimensions` | 4-way star join | 107.354 | 44.367 | **2.42x** |
| `Q4_window_running_total` | Running total window | 40.340 | 11.709 | **3.45x** |
| `Q5_cube` | Multidimensional `CUBE` | 219.785 | 21.311 | **10.31x** |
| `Q6_drill_across` | Fact-to-fact drill-across | 61.896 | 14.200 | **4.36x** |
| `Q7_learning_full_scan` | 3.6M-row scan + `COUNT(DISTINCT)` | 5,203.313 | 145.043 | **35.87x** |

- **Storage (11 mirrored tables)**: PostgreSQL `985.34 MiB` (including indexes) vs ClickHouse `148.50 MiB` on disk (`389.70 MiB` uncompressed columns).
- **Isolated 12-step verifier (`scripts/verify.py`)**: Verified end-to-end on fresh Docker volumes, covering 23 deliberate failure/recovery scenarios, live dashboard/Silver reconciliation checks, and offline unit suites. See [Verification Records](docs/verification/README.md) and [02 Dec 2026 Benchmark](docs/verification/benchmark-20261202.md).

![PostgreSQL vs ClickHouse benchmark summary](docs/images/benchmark-summary.png)

## Quickstart

### Option 1 — Zero-Infra Instant Demo (Live Cloud or Local DuckDB / Parquet)

Try the live hosted workspace immediately at **[online-learning-warehouse.streamlit.app](https://online-learning-warehouse.streamlit.app/)**, or run locally with no Docker required from the committed `4.38 MiB` Parquet snapshot (25K synthetic Gold enrollments + full OULAD marts):

```sh
python -m pip install -r demo/requirements.txt
streamlit run demo/cloud_app.py
```

If forking/redeploying on **Streamlit Community Cloud**: set **Main file path** to `demo/cloud_app.py` and select **Python `3.12`** under **Advanced settings**.

### Option 2 — Full Local Stack (Docker Compose or GitHub Codespaces)

Requires **Docker Engine** and **Docker Compose v2** (or open directly in **GitHub Codespaces** via [`.devcontainer/devcontainer.json`](.devcontainer/devcontainer.json)):

```sh
# 1. Start databases and build runner + dashboard images
docker compose up -d --wait postgres clickhouse
docker compose build runner dashboard

# 2. Full 5.72M-row synthetic run (setup -> generate -> ETL -> 123 checks -> 10 CSV reports -> benchmark)
docker compose run --rm runner python cli.py all

# 3. Optional: ingest the real OULAD dataset (10.65M VLE rows, ~47 MB Figshare download)
docker compose run --rm runner python cli.py oulad --export-parquet demo/snapshot/oulad

# 4. Open the 7-page Streamlit dashboard at http://localhost:8501
docker compose --profile demo up -d --wait dashboard
```

Common operational and verification commands:

```sh
# Incremental CDC cycle, diagnostics, and isolated 12-step Docker acceptance suite
docker compose run --rm runner python -m demo.seed_incremental
docker compose run --rm runner python cli.py pipeline --mode incremental
docker compose run --rm runner python cli.py doctor
python scripts/verify.py

# Lint, format, and all 76 offline unit tests locally
python -m pip install -r requirements.lock.txt -r demo/requirements.lock.txt -r requirements-dev.txt
python scripts/check.py --fail-on-skip
```

## Repository Structure

| Path | Contents |
|---|---|
| `cli.py` | Unified CLI (`setup`, `generate`, `pipeline`, `validate`, `reports`, `benchmark`, `doctor`, `oulad`, `all`) |
| `oltp/` | 3NF source schema, transactional change-journal triggers, deterministic synthetic generator |
| `etl/` | Bootstrap, schema guard, validator, Safe-XID watermark, Silver staging, Gold build, 123-check gate, crash recovery, `doctor` |
| `oulad/` | CC BY 4.0 OULAD downloader (MD5-verified), PostgreSQL Silver + ClickHouse `gold_oulad` loader, 25-check gate |
| `dw/ddl/` | PostgreSQL + ClickHouse DDL for both the synthetic warehouse and OULAD marts |
| `analytics/` & `benchmark/` | 10 analytical SQL queries (`R01–R10`), SHA-256 CSV exporter, and PostgreSQL vs ClickHouse benchmark |
| `demo/` | 7-page Streamlit workspace, DuckDB/Parquet backend (`demo/parquet_backend.py`), `demo/cloud_app.py`, committed Parquet snapshot |
| `tests/` & `scripts/` | 76 offline unit tests, fault-injection scenarios, Ruff/test runner, Parquet exporter, and 12-step Docker verifier |
| `docs/` | [Documentation Hub](docs/README.md) · [Architecture](docs/architecture.md) · [OULAD Insights](docs/oulad_insights.md) · [Data Dictionary](docs/data_dictionary.md) · [Benchmark](docs/benchmark.md) · [Security](SECURITY.md) |
