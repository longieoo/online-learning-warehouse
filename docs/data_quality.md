# Data Quality, Contracts & Quarantine

The warehouse enforces a **fail-closed, no-silent-row-drop** quality architecture across three stages: schema contract enforcement, row-level quarantine in PostgreSQL, and a 123-check Gold candidate gate in ClickHouse before publication.

## 1. Schema Guard (`etl/schema_guard.py`)

Before loading a batch into `silver.*`, the pipeline validates the incoming columns and types against the explicit business-column contract:

- **Additive source columns** outside the contract are ignored so non-breaking upstream additions do not stop ingestion.
- **Missing required columns or incompatible types** abort extraction immediately before any partial candidate publication occurs.
- **Strict normalization** checks `bigint` 64-bit signed integer bounds (`-2^63` to `2^63 - 1`), parses timestamps into UTC (preserving nullable `completed_at` on open enrollments), trims text, lowercases `email`, and uppercases `country`.
- Type or column-shape failures emit `ERR_SCHEMA_TYPE_MISMATCH`.

## 2. Row-Level Validation & Quarantine (`etl/validator.py`, `etl/stage.py`)

Every row passing type normalization is checked against business rules before entering `silver.*`:

| Error Code | Rule Enforced |
|---|---|
| `ERR_EMPTY_VALUE` | Required text fields cannot be empty after trimming |
| `ERR_INVALID_DOMAIN` | `*_id` keys, `total_questions`, `attempt_number`, and `position` must be positive; `correct_count`, `time_spent_seconds`, and `lessons_completed` must be non-negative; `refunded` must be `0` or `1` |
| `ERR_INVALID_EMAIL` | Normalized lowercase email must match `[^@\s]+@[^@\s]+\.[^@\s]+` |
| `ERR_NEGATIVE_AMOUNT` | `price_vnd`, `original_vnd`, `discount_vnd`, and `charged_vnd` must be non-negative |
| `ERR_INVALID_AMOUNT` | `charged_vnd` must equal `original_vnd - discount_vnd` |
| `ERR_INVALID_SCORE` | `correct_count` cannot exceed `total_questions` |
| `ERR_TIME_INCONSISTENCY` | Enrollment `completed_at` cannot precede `enrolled_at`; SCD2 history requires `valid_from < valid_to` |

```mermaid
flowchart LR
  I[Incoming Row] --> V{Valid Contract & Rules?}
  V -->|Valid| S[(Silver & Gold)]
  V -->|Invalid New Row| Q[(Quarantine + JSON)]
  V -->|Invalid Update| K[Keep Clean Silver + Quarantine Delta]
  Q -->|Upstream Fix / Delete| R[Auto-Resolve Quarantine]
  R --> S
```

**Quarantine semantics (`quarantine.quarantine_records`):**
- Invalid **new** records are written to `quarantine.quarantine_records` with table name, source ID, error code, rejection reason, and raw JSON payload, while clean records in the same batch proceed normally.
- Invalid **updates** to an existing clean record are quarantined **without overwriting** the last known clean row in `silver.*`.
- A valid subsequent correction (or deletion of the bad source row) automatically marks the open quarantine record resolved.

## 3. Fail-Closed 123-Check Gold Gate (`etl/validate.py`)

Candidate Gold tables are built in `gold_build` and must pass **all 123 automated checks** before any table exchange into `gold`:

1. **Silver & Source Floor Checks**: exact Silver row counts, unique positive primary keys, clean unique emails, and `DW_MIN_SOURCE_ROWS` threshold protection (default `5,000,000` for production-scale datasets, configurable to `0` for small fixtures).
2. **Dimension & Calendar Integrity**: exact source-to-dimension counts, unique surrogate keys (`*_sk`), 1,097-day calendar coverage (`2022-01-01`..`2024-12-31` including leap day `2024-02-29` plus unknown key `0`).
3. **SCD Type 2 Continuity**: every learner has exactly one `is_current = 1` row, no overlapping or gapped `[valid_from, valid_to)` intervals, and every event's timestamp falls strictly inside `[valid_from, valid_to)` of its linked `dim_user` row.
4. **Fact Referential & Domain Integrity**: zero orphan dimension keys across all 4 facts, date-key alignment (`toYYYYMMDD(event_time)`), `2022–2024` three-year coverage, course consistency for lessons/quizzes, enrollment identity & timestamp precedence, lesson totals parity, quiz pass rule (`correct_count * 100 >= total_questions * 70`), and `fact_payments` arithmetic (`net_vnd = charged_vnd * (1 - refunded) >= 0`).
5. **Zero-Tolerance Financial & Summary Reconciliation**: `sum(net_vnd)`, `sum(charged_vnd)`, and `sum(discount_vnd)` in `gold_build.fact_payments` must match `silver.payments` to **0 VND**, and `mv_monthly_revenue_summary` / `mv_course_completion_stats` must match their underlying facts exactly.
6. **All-Column Content Fingerprints**: order-independent SHA/XOR-style fingerprints across every column (including `NULL`s) detect even same-row-count out-of-band mutations.

## 4. Recoverable Publication (`etl/load_clickhouse.py`, `etl/pipeline.py`)

Before exchanging the first table, the pipeline persists a durable publication plan (candidate and prior table UUIDs) in PostgreSQL (`staging.pipeline_runs`). If interrupted mid-exchange, the next pipeline run detects the incomplete plan, compares live ClickHouse table UUIDs, and restores the warehouse to a consistent state before proceeding.
