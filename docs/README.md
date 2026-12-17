# Documentation Index

Technical documentation for **Online Learning Warehouse** (`longieoo/online-learning-warehouse`).

| Document | Audience | Contents |
|---|---|---|
| [Architecture](architecture.md) | Engineers & reviewers | Layered data boundaries, Galaxy Schema, SCD Type 2 `ASOF JOIN`, `ReplacingMergeTree`, safe-XID ingestion, and crash recovery |
| [Source-to-Target Mapping](mapping.md) | Engineers & analysts | OLTP-to-Silver normalization, dimension surrogate keys, fact grains, drill-across rules, and report lineage |
| [Data Dictionary](data_dictionary.md) | Analysts & engineers | Generated table-by-table column specification across OLTP, Silver, Control, Quarantine, and Gold |
| [Data Quality & Quarantine](data_quality.md) | Engineers & operators | Schema Guard contract rules, row-level quarantine codes, 123-check fail-closed Gold gate, and recovery boundaries |
| [Benchmark Methodology](benchmark.md) | Performance reviewers | PostgreSQL vs ClickHouse protocol, parity verification, resource budgets, storage scope, and comparison chart |
| [Operations & Runbook](runbook.md) | Operators & CI maintainers | Startup, incremental updates, snapshot export, failed publication recovery, resource limits, and verification levels |
| [Verification & Benchmark Records](verification/README.md) | Auditors & reviewers | Verified 5.72M-row benchmark results, CI workflows, and local reproduction instructions |
| [Security Policy](../SECURITY.md) | Operators | Loopback binding, least-privilege roles, local demo defaults, and pre-deployment requirements |
| [Contributing Guide](../CONTRIBUTING.md) | Contributors | Development setup, style rules, offline checks, and pull request expectations |
| [MIT License](../LICENSE) | All users | Open-source license terms |
