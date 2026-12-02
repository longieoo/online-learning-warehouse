"""Export committed Gold Parquet and operational control snapshots for offline/cloud demo mode."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sys

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from etl.common import ARTIFACTS, ch_connect, project_lock, require_success, staging_connect  # noqa: E402

GOLD_EXPORTS = {
    "dim_course": "SELECT course_sk, course_id, title, category, difficulty, instructor_id, price_vnd FROM gold.dim_course",
    "dim_instructor": "SELECT instructor_sk, instructor_id, full_name, expertise FROM gold.dim_instructor",
    "dim_payment_method": "SELECT method_sk, method_id, method_name FROM gold.dim_payment_method",
    "dim_quiz": "SELECT quiz_sk, quiz_id, course_id, title, total_questions FROM gold.dim_quiz",
    "dim_user": "SELECT user_sk, user_id, city FROM gold.dim_user",
    "fact_enrollments": (
        "SELECT enrollment_id, user_sk, course_sk, instructor_sk, enrolled_date_sk, "
        "completed_date_sk, enrolled_at, completed_at, lessons_completed, is_completed "
        "FROM gold.fact_enrollments"
    ),
    "fact_payments": (
        "SELECT payment_id, enrollment_id, user_sk, course_sk, instructor_sk, method_sk, "
        "date_sk, paid_at, original_vnd, discount_vnd, charged_vnd, refunded, net_vnd "
        "FROM gold.fact_payments"
    ),
    "fact_quiz_attempts": (
        "SELECT attempt_id, enrollment_id, user_sk, course_sk, quiz_sk, date_sk, "
        "attempted_at, correct_count, total_questions, time_spent_seconds, is_passed "
        "FROM gold.fact_quiz_attempts"
    ),
    "fact_lesson_completions": (
        "SELECT enrollment_id, course_sk, completed_at, time_spent_seconds "
        "FROM gold.fact_lesson_completions"
    ),
}


def _write_parquet(frame, path):
    table = pa.Table.from_pandas(frame, preserve_index=False)
    pq.write_table(table, path, compression="zstd")
    return path.stat().st_size


def export_snapshot(out_dir):
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    sizes = {}
    with project_lock(shared=True):
        manifest = require_success()
        with closing(ch_connect()) as ch:
            for name, sql in GOLD_EXPORTS.items():
                frame = ch.query_df(sql)
                sizes[f"{name}.parquet"] = _write_parquet(frame, target / f"{name}.parquet")
        with closing(staging_connect()) as pg, pg.cursor() as cursor:
            cursor.execute(
                """SELECT table_name, error_code, count(*) AS records,
                    count(*) FILTER(WHERE resolved_at IS NULL) AS open_records
                FROM quarantine.quarantine_records GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2"""
            )
            quarantine = pd.DataFrame(
                cursor.fetchall(), columns=["Table", "Error code", "Total", "Open"]
            )
            cursor.execute(
                """SELECT table_name, source_id, error_code, rejection_reason, detected_at, resolved_at
                FROM quarantine.quarantine_records ORDER BY detected_at DESC, table_name, source_id LIMIT 50"""
            )
            recent_errors = pd.DataFrame(
                cursor.fetchall(),
                columns=[
                    "Table",
                    "Source ID",
                    "Error code",
                    "Reason",
                    "Detected at",
                    "Resolved at",
                ],
            )
            cursor.execute(
                """SELECT run_id, phase, started_at, finished_at,
                    manifest->>'mode' AS mode, manifest->>'seconds' AS seconds
                FROM staging.pipeline_runs ORDER BY started_at DESC, run_id LIMIT 10"""
            )
            runs = pd.DataFrame(
                cursor.fetchall(),
                columns=["Run ID", "Phase", "Started at", "Finished at", "Mode", "Seconds"],
            )
        sizes["quarantine.parquet"] = _write_parquet(quarantine, target / "quarantine.parquet")
        sizes["recent_errors.parquet"] = _write_parquet(
            recent_errors, target / "recent_errors.parquet"
        )
        sizes["runs.parquet"] = _write_parquet(runs, target / "runs.parquet")

    (target / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    quality_src = ARTIFACTS / "quality.json"
    if quality_src.is_file():
        (target / "quality.json").write_text(
            quality_src.read_text(encoding="utf-8"), encoding="utf-8"
        )

    total_mib = round(sum(sizes.values()) / (1024 * 1024), 2)
    print(f"[snapshot] Exported synthetic Gold snapshot to {target} ({total_mib} MiB).", flush=True)
    return sizes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=str(ROOT / "demo" / "snapshot"))
    args = parser.parse_args(argv)
    export_snapshot(args.out_dir)


if __name__ == "__main__":
    main()
