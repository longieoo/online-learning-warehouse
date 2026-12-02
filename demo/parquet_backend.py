"""DuckDB over Parquet snapshot backend for zero-infrastructure / Streamlit Cloud demos."""

from datetime import datetime
import json
import os
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def snapshot_dir():
    return Path(os.getenv("DW_PARQUET_DIR", str(ROOT / "demo" / "snapshot")))


def _read_manifest(directory):
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("No Parquet snapshot manifest found under " + str(directory))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("status") != "success":
        raise RuntimeError("Snapshot manifest is not successful")
    return manifest


def _parquet(directory, name):
    path = directory / f"{name}.parquet"
    if not path.is_file():
        raise RuntimeError(f"Missing Parquet snapshot file: {path}")
    return str(path).replace("'", "''")


def _connect(directory):
    con = duckdb.connect(":memory:")
    for name in (
        "dim_course",
        "dim_instructor",
        "dim_payment_method",
        "dim_quiz",
        "dim_user",
        "fact_enrollments",
        "fact_payments",
        "fact_quiz_attempts",
        "fact_lesson_completions",
    ):
        con.execute(
            f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{_parquet(directory, name)}')"
        )
    return con


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    return value


def options():
    directory = snapshot_dir()
    manifest = _read_manifest(directory)
    with _connect(directory) as con:
        categories = [
            row[0]
            for row in con.execute(
                "SELECT DISTINCT category FROM dim_course ORDER BY category"
            ).fetchall()
        ]
        min_d, max_d = con.execute(
            "SELECT MIN(CAST(enrolled_at AS DATE)), MAX(CAST(enrolled_at AS DATE)) FROM fact_enrollments"
        ).fetchone()
    return manifest, categories, (_as_date(min_d), _as_date(max_d))


def snapshot(run_id, start, end, categories, comparison_period_fn, frame_columns):
    directory = snapshot_dir()
    manifest = _read_manifest(directory)
    if manifest["run_id"] != run_id:
        raise RuntimeError("The published snapshot changed. Refresh to read the new version.")
    placeholders = ",".join(["?"] * len(categories))

    def query(con, name, sql, q_start, q_end):
        frame = con.execute(sql, [q_start, q_end, *categories]).fetchdf()
        if frame.empty:
            return pd.DataFrame(columns=frame_columns[name])
        frame.columns = frame_columns[name]
        return frame

    def scope(event):
        return f"CAST({event} AS DATE) BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) AND c.category IN ({placeholders})"

    with _connect(directory) as con:
        finance = query(
            con,
            "finance",
            f"""SELECT DATE_TRUNC('month', CAST(p.paid_at AS TIMESTAMP))::DATE AS month,
                COALESCE(SUM(p.net_vnd), 0) AS net_vnd,
                COALESCE(SUM(p.original_vnd), 0) AS gross_vnd,
                COALESCE(SUM(p.discount_vnd), 0) AS discount_vnd,
                COALESCE(SUM(p.charged_vnd * p.refunded), 0) AS refund_vnd,
                COUNT(*) AS payments,
                COALESCE(SUM(p.refunded), 0) AS refunds
            FROM fact_payments p JOIN dim_course c USING (course_sk)
            WHERE {scope("p.paid_at")} GROUP BY month ORDER BY month""",
            start,
            end,
        )
        funnel = query(
            con,
            "funnel",
            f"""SELECT COUNT(*) AS enrolled,
                COUNT(*) FILTER (WHERE e.lessons_completed > 0) AS started,
                COALESCE(SUM(e.is_completed), 0) AS completed,
                AVG(CAST(e.completed_at AS DATE) - CAST(e.enrolled_at AS DATE)) FILTER (WHERE e.is_completed = 1) AS avg_days
            FROM fact_enrollments e JOIN dim_course c USING (course_sk)
            WHERE {scope("e.enrolled_at")}""",
            start,
            end,
        )
        courses = query(
            con,
            "courses",
            f"""SELECT c.category,
                COUNT(*) AS enrollments,
                COALESCE(SUM(e.is_completed), 0) AS completions,
                ROUND(100.0 * COALESCE(SUM(e.is_completed), 0) / NULLIF(COUNT(*), 0), 2) AS completion_pct
            FROM fact_enrollments e JOIN dim_course c USING (course_sk)
            WHERE {scope("e.enrolled_at")} GROUP BY c.category ORDER BY enrollments DESC""",
            start,
            end,
        )
        enrollment_trend = query(
            con,
            "enrollment_trend",
            f"""SELECT DATE_TRUNC('month', CAST(e.enrolled_at AS TIMESTAMP))::DATE AS month,
                COUNT(*) AS enrollments,
                COALESCE(SUM(e.is_completed), 0) AS completions
            FROM fact_enrollments e JOIN dim_course c USING (course_sk)
            WHERE {scope("e.enrolled_at")} GROUP BY month ORDER BY month""",
            start,
            end,
        )
        revenue_categories = query(
            con,
            "revenue_categories",
            f"""SELECT c.category,
                COALESCE(SUM(p.net_vnd), 0) AS net_vnd,
                COUNT(*) AS payments
            FROM fact_payments p JOIN dim_course c USING (course_sk)
            WHERE {scope("p.paid_at")} GROUP BY c.category ORDER BY net_vnd DESC, c.category""",
            start,
            end,
        )
        methods = query(
            con,
            "methods",
            f"""SELECT m.method_name,
                COALESCE(SUM(p.net_vnd), 0) AS net_vnd,
                COUNT(*) AS payments
            FROM fact_payments p
            JOIN dim_course c USING (course_sk)
            JOIN dim_payment_method m USING (method_sk)
            WHERE {scope("p.paid_at")} GROUP BY m.method_name ORDER BY net_vnd DESC, m.method_name""",
            start,
            end,
        )
        quiz = query(
            con,
            "quiz",
            f"""SELECT d.quiz_id,
                d.title AS quiz_title,
                c.category,
                COUNT(*) AS attempts,
                ROUND(100.0 * AVG(CAST(q.is_passed AS DOUBLE)), 2) AS pass_pct,
                ROUND(100.0 * AVG(CAST(q.correct_count AS DOUBLE) / q.total_questions), 2) AS avg_score_pct,
                COALESCE(SUM(q.is_passed), 0) AS passed,
                COALESCE(SUM(q.correct_count), 0) AS correct_answers,
                COALESCE(SUM(q.total_questions), 0) AS question_count,
                CORR(CAST(q.time_spent_seconds AS DOUBLE), CAST(q.correct_count AS DOUBLE) / q.total_questions) AS duration_score_corr
            FROM fact_quiz_attempts q
            JOIN dim_course c USING (course_sk)
            JOIN dim_quiz d USING (quiz_sk)
            WHERE {scope("q.attempted_at")}
            GROUP BY d.quiz_id, d.title, c.category
            ORDER BY attempts DESC, d.quiz_id""",
            start,
            end,
        )
        instructors = query(
            con,
            "instructors",
            f"""SELECT i.instructor_id,
                i.full_name,
                COALESCE(SUM(p.net_vnd), 0) AS net_vnd,
                COUNT(*) AS payments
            FROM fact_payments p
            JOIN dim_course c USING (course_sk)
            JOIN dim_instructor i USING (instructor_sk)
            WHERE {scope("p.paid_at")}
            GROUP BY i.instructor_id, i.instructor_sk, i.full_name
            ORDER BY net_vnd DESC, i.instructor_sk
            LIMIT 15""",
            start,
            end,
        )
        cities = query(
            con,
            "cities",
            f"""SELECT u.city,
                COALESCE(SUM(p.net_vnd), 0) AS net_vnd,
                COUNT(*) AS payments
            FROM fact_payments p
            JOIN dim_course c USING (course_sk)
            JOIN dim_user u USING (user_sk)
            WHERE {scope("p.paid_at")}
            GROUP BY u.city
            ORDER BY net_vnd DESC, u.city""",
            start,
            end,
        )
        baseline = None
        if previous := comparison_period_fn(start, end):
            prior_money = query(
                con,
                "prior_money",
                f"""SELECT COALESCE(SUM(p.net_vnd), 0) AS net_vnd, COUNT(*) AS payments
                FROM fact_payments p JOIN dim_course c USING (course_sk)
                WHERE {scope("p.paid_at")}""",
                previous[0],
                previous[1],
            ).iloc[0]
            prior_learning = query(
                con,
                "prior_learning",
                f"""SELECT COUNT(*) AS enrolled, COALESCE(SUM(e.is_completed), 0) AS completed
                FROM fact_enrollments e JOIN dim_course c USING (course_sk)
                WHERE {scope("e.enrolled_at")}""",
                previous[0],
                previous[1],
            ).iloc[0]
            baseline = dict(
                start=previous[0],
                end=previous[1],
                net_vnd=int(prior_money.net_vnd),
                payments=int(prior_money.payments),
                enrolled=int(prior_learning.enrolled),
                completed=int(prior_learning.completed),
            )
    return dict(
        manifest=manifest,
        finance=finance,
        funnel=funnel,
        courses=courses,
        enrollment_trend=enrollment_trend,
        revenue_categories=revenue_categories,
        methods=methods,
        baseline=baseline,
        quiz=quiz,
        instructors=instructors,
        cities=cities,
    )


def operations_snapshot(run_id):
    directory = snapshot_dir()
    manifest = _read_manifest(directory)
    if manifest["run_id"] != run_id:
        raise RuntimeError("The published snapshot changed. Refresh to read the new version.")
    quarantine = pd.read_parquet(directory / "quarantine.parquet")
    recent_errors = pd.read_parquet(directory / "recent_errors.parquet")
    runs = pd.read_parquet(directory / "runs.parquet")
    return dict(manifest=manifest, quarantine=quarantine, recent_errors=recent_errors, runs=runs)


def detail(run_id, kind, start, end, categories):
    if kind not in {"study", "movers"}:
        raise ValueError("Unknown drilldown")
    directory = snapshot_dir()
    manifest = _read_manifest(directory)
    if manifest["run_id"] != run_id:
        raise RuntimeError("Snapshot changed; refresh the portal")
    placeholders = ",".join(["?"] * len(categories))
    if kind == "study":
        sql = f"""WITH study AS (
            SELECT l.enrollment_id, l.course_sk, SUM(l.time_spent_seconds) AS study_seconds
            FROM fact_lesson_completions l JOIN dim_course c USING (course_sk)
            WHERE CAST(l.completed_at AS DATE) BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
              AND c.category IN ({placeholders})
            GROUP BY l.enrollment_id, l.course_sk
        ), scores AS (
            SELECT q.enrollment_id, q.course_sk, AVG(CAST(q.correct_count AS DOUBLE) / q.total_questions) AS score
            FROM fact_quiz_attempts q JOIN dim_course c USING (course_sk)
            WHERE CAST(q.attempted_at AS DATE) BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
              AND c.category IN ({placeholders})
            GROUP BY q.enrollment_id, q.course_sk
        )
        SELECT c.course_id, c.title, COUNT(*) AS enrollments,
            CORR(CAST(study_seconds AS DOUBLE), score) AS correlation
        FROM scores
        JOIN study USING (enrollment_id, course_sk)
        JOIN dim_course c USING (course_sk)
        GROUP BY c.course_id, c.title
        HAVING COUNT(*) > 1
        ORDER BY enrollments DESC, c.course_id"""
        params = [start, end, *categories, start, end, *categories]
        columns = ["course_id", "title", "enrollments", "correlation"]
    else:
        sql = f"""SELECT u.city, EXTRACT(YEAR FROM CAST(p.paid_at AS TIMESTAMP))::INT AS year,
            COALESCE(SUM(p.net_vnd), 0) AS net_vnd
        FROM fact_payments p
        JOIN dim_course c USING (course_sk)
        JOIN dim_user u USING (user_sk)
        WHERE CAST(p.paid_at AS DATE) BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
          AND c.category IN ({placeholders})
          AND u.user_id IN (
            SELECT user_id FROM dim_user GROUP BY user_id HAVING COUNT(DISTINCT city) > 1
          )
        GROUP BY u.city, year
        ORDER BY u.city, year"""
        params = [start, end, *categories]
        columns = ["city", "year", "net_vnd"]

    with _connect(directory) as con:
        frame = con.execute(sql, params).fetchdf()
    if frame.empty:
        return pd.DataFrame(columns=columns)
    frame.columns = columns
    return frame


def oulad_snapshot():
    oulad_dir = snapshot_dir() / "oulad"
    manifest_path = oulad_dir / "oulad_manifest.json"
    if not manifest_path.is_file():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    quality_path = oulad_dir / "oulad_quality.json"
    quality = json.loads(quality_path.read_text(encoding="utf-8")) if quality_path.is_file() else {}
    return dict(
        manifest=manifest,
        quality=quality,
        early=pd.read_parquet(oulad_dir / "mart_oulad_early_engagement.parquet"),
        late=pd.read_parquet(oulad_dir / "mart_oulad_late_submissions.parquet"),
        modules=pd.read_parquet(oulad_dir / "mart_oulad_module_outcomes.parquet"),
        weekly=pd.read_parquet(oulad_dir / "mart_oulad_weekly_signal.parquet"),
    )
