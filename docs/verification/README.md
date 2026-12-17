# Verification & Benchmark Records

Runtime logs and smoke receipts under `artifacts/` stay outside Git. This directory records verified benchmark results and how checks are reproduced.

## Full-scale 5.72M-row benchmark (02 December 2026)

1. **End-to-end 5.72M-row execution (`cli.py all`, 500,000 enrollments / 5,722,103 source rows)**:
   - Synthetic generation completed in **153.64 s**; full ETL (`run_id`: `0ecac94d4dce4adeaa5026a2c3b0408e`) completed in **169.619 s** (Python peak RSS `251.13 MiB`) with **123/123 quality checks** passing and zero-error VND revenue reconciliation.
   - All 10 analytical CSV reports exported with SHA-256 manifest, followed by the full **ClickHouse vs PostgreSQL parity and timing benchmark** ([02 Dec 2026 benchmark record](benchmark-20261202.md)): all 11 mirrored tables matched full-row SHA-256 hashes, all 7 query pairs matched multisets, and ClickHouse median latency improved from **1.30x (`Q2`)** to **35.87x (`Q7`)** (`148.50 MiB` compressed on disk vs `985.34 MiB` in PostgreSQL).
   - Operational validation on the live 5.72M-row stack verified incremental delta ingestion (`+10,000` quiz attempts), duplicate-free update consolidation via `ReplacingMergeTree`, and Quarantine isolation (`5` invalid-email users captured in `quarantine.quarantine_records`, `0` dirty rows in `gold.dim_user`).

## Automated CI & Isolated Verifier

- **GitHub Actions CI**:
  - [`.github/workflows/smoke.yml`](../../.github/workflows/smoke.yml) runs `python scripts/check.py --fail-on-skip` (Ruff + offline unit tests) followed by the full isolated Docker suite (`python scripts/verify.py`) on every push and pull request.
  - [`.github/workflows/security.yml`](../../.github/workflows/security.yml) runs `gitleaks` history/tree secret scanning and `pip-audit` against `requirements.lock.txt` and `demo/requirements.lock.txt`.
- **Isolated Docker verifier ([`scripts/verify.py`](../../scripts/verify.py))**: Provisions a fresh isolated Compose project, runs `cli.py all --enrollments 5000 --runs 3`, integration tests, strict dashboard unit checks, deliberate fault-injection & crash-recovery scenarios, live dashboard-to-Silver reconciliation, and `cli.py doctor`.

## Reproducing checks locally

```sh
# Formatting, lint, and all offline unit tests (requires runner + dashboard deps)
python scripts/check.py --fail-on-skip

# Full isolated fresh-volume Docker suite (requires only host Python + Docker)
python scripts/verify.py
```

See the [Runbook](../../docs/runbook.md) for resource limit configuration, recovery rules, and verification scope boundaries.
