# Documentation Index

Technical documentation for **Online Learning Warehouse** (`longieoo/online-learning-warehouse`).

| Document | Audience | Contents |
|---|---|---|
| [Architecture](architecture.md) | Engineers & reviewers | Layered data boundaries, Galaxy Schema, SCD Type 2 `ASOF JOIN`, `ReplacingMergeTree`, safe-XID ingestion, and crash recovery |
| [Source-to-Target Mapping](mapping.md) | Engineers & analysts | OLTP-to-Silver normalization, dimension surrogate keys, fact grains, drill-across rules, and report lineage |
| [Data Dictionary](data_dictionary.md) | Analysts & engineers | Generated table-by-table column specification across OLTP, Silver, Control, Quarantine, and Gold |
| [Data Quality & Quarantine](data_quality.md) | Engineers & operators | Schema Guard contract rules, row-level quarantine codes, 123-check fail-closed Gold gate, and recovery boundaries |
| [OULAD Business Insights](oulad_insights.md) | Analysts & recruiters | Real-world Open University cohort findings across 10.65M VLE interactions (CC BY 4.0) and early intervention recommendations |
| [Benchmark Methodology](benchmark.md) | Performance reviewers | PostgreSQL vs ClickHouse protocol, parity verification, resource budgets, storage scope, and historical charts |
| [Operations & Verification](operations.md) | Operators & CI maintainers | Offline checks, isolated Docker verification, container resource limits, and recovery boundaries |
| [Runbook](runbook.md) | Operators | Startup, incremental cycles, failed publication recovery, benchmark runs, and safe stop/backup notes |
| [Verification Records](verification/README.md) | Auditors & reviewers | Dated acceptance receipts separating the historical 5.72M-row benchmark from the upgraded smoke suite |
| [Security Policy](../SECURITY.md) | Operators | Loopback binding, least-privilege roles, local demo defaults, and pre-deployment requirements |
| [Contributing Guide](../CONTRIBUTING.md) | Contributors | Development setup, style rules, offline checks, and pull request expectations |
