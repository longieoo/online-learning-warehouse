# Online Learning Warehouse

[![Warehouse checks](https://github.com/longieoo/online-learning-warehouse/actions/workflows/smoke.yml/badge.svg)](https://github.com/longieoo/online-learning-warehouse/actions/workflows/smoke.yml)

**PostgreSQL 16 · ClickHouse 24.8 · Python 3.12 · Streamlit · Docker Compose**

An end-to-end **PostgreSQL-to-ClickHouse** analytical data warehouse for an online learning platform, built to demonstrate transactional incremental ingestion, historical attribution (**SCD Type 2** + `ASOF JOIN`), a **123-check fail-closed quality gate**, recoverable table publication, equivalent cross-engine SQL benchmarking, and a **6-page Streamlit analytics workspace**.

The entire stack runs locally with Docker Compose and deterministic synthetic data (**500,000 enrollments / 5,722,103 source rows** across 2022–2024 in the full configuration) with no real learner records.

![Overview dashboard](docs/images/dashboard-overview.jpg)

## Key Engineering Highlights

- **Galaxy Schema across incompatible grains**: Separates four fact tables (`fact_enrollments`, `fact_payments`, `fact_lesson_completions`, `fact_quiz_attempts`) sharing seven conformed dimensions (`dim_user`, `dim_course`, `dim_instructor`, `dim_lesson`, `dim_quiz`, `dim_payment_method`, `dim_date`), avoiding fan-out revenue duplication via aggregate-before-join drill-across queries.
- **Historical attribution & accumulating snapshots**: Tracks learner profile history in `dim_user` (SCD Type 2 half-open `[valid_from, valid_to)` intervals) matched at event time via ClickHouse `ASOF LEFT JOIN`, while consolidating enrollment progress updates with `ReplacingMergeTree(updated_at)`.
- **Transactional incremental ETL (`Safe-XID`)**: Captures source inserts, updates, and deletes in `oltp.change_journal` via triggers, gates extraction below `pg_snapshot_xmin(pg_current_snapshot())` so late-committing transactions are never skipped, and maintains durable tombstones against stale replay.
- **Schema Guard, Quarantine & 123-check quality gate**: Ignores additive non-contract columns, stops on breaking schema drift, isolates invalid rows in `quarantine.quarantine_records` (retaining the last clean Silver row on invalid updates and auto-resolving on upstream fix), and enforces 123 automated checks (including 0-VND revenue reconciliation and all-column content fingerprints) on `gold_build` before publication.
- **Recoverable publication & concurrency safety**: Coordinates writers and readers via PostgreSQL advisory locks, persists UUID swap plans in `staging.pipeline_runs` prior to `EXCHANGE TABLES` for crash recovery, and validates empty incremental runs against live Gold fingerprints.

## Architecture

```mermaid
flowchart LR
  O[(PostgreSQL OLTP)] --> J[Change Journal Triggers]
  O --> E[Python ETL & Schema Guard]
  J --> E
  E --> Q[(Quarantine)]
  E --> S[(PostgreSQL Silver)]
  S --> B[ClickHouse gold_build]
  B --> G{123-Check Gate}
  G -->|pass| P[Recoverable UUID Swap]
  G -->|fail| K[Retain Committed Gold]
  P --> W[(ClickHouse Gold)]
  W --> D[Streamlit Dashboard]
  W --> R[10 CSV Reports]
  W --> M[PostgreSQL Benchmark Mirror]
```

| Layer | Location | Purpose |
|---|---|---|
| Operational source | `learning_oltp.oltp` | 11 normalized 3NF tables + transactional change journal |
| Quarantine | `dwh_staging.quarantine` | Rejected records with error code, reason, and raw JSON payload |
| Silver | `dwh_staging.silver` | Type-normalized, deduplicated current rows |
| Control | `dwh_staging.staging` | Safe XID checkpoints, revision tombstones, pending deltas, swap plans |
| Candidate / Serving | ClickHouse `gold_build` → `gold` | 4 facts, 7 dimensions, 2 materialized summary tables |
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
- **Isolated 12-step verifier (`scripts/verify.py`)**: Verified end-to-end on fresh Docker volumes (`74.9 s`), covering 23 deliberate failure/recovery scenarios (advisory lock contention, late commits, schema drift, quarantine & fix resolution, deletes & tombstone protection, quality-gate rejection, and crash recovery mid-`EXCHANGE TABLES`), 15 live dashboard/Silver reconciliation checks, and offline unit suites. See [Verification Records](docs/verification/README.md) and [02 Dec 2026 Benchmark](docs/verification/benchmark-20261202.md).

![PostgreSQL vs ClickHouse benchmark summary](docs/images/benchmark-summary.png)

## Analytics Workspace

The Streamlit app (`http://localhost:8501`) spans **Overview**, **Finance**, **Learning**, **Quizzes**, **Markets**, and **Quality & operations**, reading committed snapshots under a shared PostgreSQL advisory lock with formula-safe CSV exports and live quarantine inspection.

![Quizzes analysis page](docs/images/dashboard-quizzes.jpg)

![Quality & operations page](docs/images/dashboard-operations.jpg)

## Quickstart

Requires **Docker Engine** and **Docker Compose v2** (Linux containers).

```sh
# 1. Start databases and build runner + dashboard images
docker compose up -d --wait postgres clickhouse
docker compose build runner dashboard

# 2. Full 5.72M-row run (setup -> generate -> ETL -> 123 checks -> 10 CSV reports -> benchmark)
docker compose run --rm runner python cli.py all

# Or run a fast 5,000-enrollment smoke fixture instead:
# docker compose run --rm -e DW_MIN_SOURCE_ROWS=0 runner python cli.py all --enrollments 5000 --runs 3

# 3. Open the Streamlit dashboard at http://localhost:8501
docker compose --profile demo up -d --wait dashboard
```

Common operational commands:

```sh
# Simulate incremental source changes, run incremental ETL, check health, and export CSVs
docker compose run --rm runner python -m demo.seed_incremental
docker compose run --rm runner python cli.py pipeline --mode incremental
docker compose run --rm runner python cli.py doctor
docker compose run --rm runner python cli.py reports

# Run the isolated 12-step Docker acceptance suite (Windows: scripts\verify.ps1)
python scripts/verify.py

# Run Ruff lint/format + offline unit tests locally
python -m pip install -r requirements.lock.txt -r demo/requirements.lock.txt -r requirements-dev.txt
python scripts/check.py --fail-on-skip
```

## Repository Structure

| Path | Contents |
|---|---|
| `cli.py` | Unified CLI (`setup`, `generate`, `pipeline`, `validate`, `reports`, `benchmark`, `doctor`, `all`) |
| `oltp/` | 3NF source schema, transactional change-journal triggers, deterministic synthetic generator |
| `etl/` | Bootstrap, schema guard, validator, Safe-XID watermark, Silver staging, Gold build, 123-check gate, crash recovery, `doctor` |
| `dw/ddl/` | Staging/control/quarantine DDL, ClickHouse Gold schema, and materialized views |
| `analytics/` | 10 analytical SQL queries (`R01–R10`) and SHA-256 CSV bundle exporter |
| `benchmark/` | PostgreSQL mirror DDL, 7 equivalent SQL pairs (`Q1–Q7`), parity checks, and evidence publisher |
| `demo/` | 6-page Streamlit dashboard, chart builders, shared-lock queries, and incremental seeder |
| `tests/` & `scripts/` | Unit/integration tests, fault-injection scenarios, Ruff/test runner, and isolated 12-step Docker verifier |
| `docs/` | [Documentation Hub](docs/README.md) · [Architecture](docs/architecture.md) · [Data Dictionary](docs/data_dictionary.md) · [Benchmark](docs/benchmark.md) · [Runbook](docs/runbook.md) · [Security](SECURITY.md) |
