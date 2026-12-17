# Operations & Runbook

## Start and inspect

Run commands from the repository root with Docker running Linux containers. Copy `.env.example` to `.env` before creating volumes if you want different ports, passwords or resource limits. Updating environment passwords after a database exists also requires updating its database roles; editing `.env` alone does not rotate existing credentials.

```sh
docker compose up -d --wait postgres clickhouse
docker compose build runner dashboard
docker compose run --rm runner python cli.py all
docker compose --profile demo up -d --wait dashboard
```

The default source has 500,000 enrollments and more than 5.7 million rows. `all` initializes, generates only if empty, runs full ETL, exports reports and benchmarks. Ports default to PostgreSQL 55432, ClickHouse HTTP 58123 and dashboard 8501, bound only to `127.0.0.1`.

```sh
docker compose ps
docker compose logs --tail 80 postgres clickhouse dashboard
docker compose run --rm runner python cli.py doctor
```

`doctor` reads connectivity, role boundaries, publication state and open quarantine without mutating data. `setup` initializes database contracts; do not run it concurrently with ingestion or source writes.

## Normal update cycle & Parquet snapshot refresh

```sh
docker compose run --rm runner python -m demo.seed_incremental
docker compose run --rm runner python cli.py pipeline --mode incremental
docker compose run --rm runner python cli.py reports
docker compose run --rm runner python cli.py snapshot
```

The first command deliberately inserts synthetic activity; omit it when your source already contains the changes you want to process. Empty incremental runs verify Gold table UUIDs and content fingerprints before reuse. Use `python cli.py snapshot` (or `--out-dir <dir>`) to export a new committed DuckDB/Parquet demo snapshot under `demo/snapshot/`.

Open the dashboard and use **Refresh data** to load the latest committed publication under a shared advisory lock. Pipeline execution from the browser is disabled by default (`DW_DASHBOARD_ALLOW_PIPELINE=0`); enabling it is intended only for a trusted localhost operator demo and adds no authentication.

## Resource limits & UI configuration

Set resource limits in `.env` before starting services:

| Variable | Default | Applies to |
|---|---|---|
| `DW_CPUS` | `4` | PostgreSQL, ClickHouse and runner CPU quota |
| `PG_MEMORY_LIMIT` | `2g` | PostgreSQL container |
| `CH_MEMORY_LIMIT` | `3g` | ClickHouse container |
| `RUNNER_MEMORY_LIMIT` | `1500m` | ETL and benchmark client container |
| `DASHBOARD_MEMORY_LIMIT` | `1500m` | Streamlit container |
| `DW_DASHBOARD_ALLOW_PIPELINE` | `0` | Explicit local operator opt-in |

Memory strings are Docker container limits, not measured query memory. Recreate affected containers after changing limits.

## Failed ingestion or publication recovery

Inspect `artifacts/pipeline.json`, the matching run log under `artifacts/runs`, and runner logs. The latest attempt may fail while the previously committed Gold remains intact. Never delete `gold_build`, manually advance checkpoints, or drop pending changes/tombstones to suppress an error.

```sh
docker compose run --rm runner python cli.py pipeline --mode incremental
```

Retry executes durable pending-publication recovery before new ingestion: if `EXCHANGE TABLES` stopped mid-publication, the runner compares live table UUIDs against the stored swap plan in `staging.pipeline_runs` and restores consistency before continuing.

After a required source-column/type change, update schema contracts and mapping and run a full load (`--mode full`). Additive fields outside the contract are ignored. A valid source correction resolves the corresponding quarantine row; an invalid update preserves the preceding clean Silver row. Failures in cross-table or aggregate checks block candidate publication.

## Benchmark

```sh
docker compose run --rm runner python cli.py benchmark --runs 5 --warmups 2
```

This creates/replaces only the comparison mirror, verifies full-row SHA-256 parity across 11 tables and multiset output parity across 7 analytical queries, and measures queries serially. `--reuse-mirror` reuses the copy only when existing parity holds. See [benchmark methodology](benchmark.md).

## Verification levels

- **Static & offline unit checks (`python scripts/check.py --fail-on-skip`)**: runs Ruff lint/format and unit tests. Database-backed suites (`integration = True`) require `--integration` against a populated warehouse.
- **Isolated Docker verifier (`python scripts/verify.py`)**: requires only host Python and Docker. Allocates a unique Compose project (`learning-dw-smoke-*`), unused loopback ports, 2 CPU quotas, and `artifacts/verification/<project>/` without touching any main containers or volumes. Initializes 5,000 enrollments and runs full ETL, reports, benchmark parity, unit/integration suites, deliberate failure/recovery scenarios, dashboard checks and `doctor`, then stops only its own project while keeping volumes for inspection.
  - Deliberate failure scenarios enforce an isolated project marker and `DW_ALLOW_SCENARIOS=1`; never disable those guards against shared data.
  - A 5,000-enrollment smoke run validates correctness and recovery scenarios; it is not a replacement for full-scale benchmarking or backup-restoration qualification.

## Stop, retain and boundaries

```sh
docker compose stop
docker compose up -d --wait postgres clickhouse
docker compose --profile demo up -d --wait dashboard
```

These commands preserve volumes (`down -v` destroys local data). Versioned benchmark summaries live in [verification](verification/README.md); runtime artifacts, caches, credentials and database volumes stay outside Git.
