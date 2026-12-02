"""Ingest real OULAD CSVs into PostgreSQL Silver and ClickHouse Gold analytical marts."""

from contextlib import closing
import json
import os
from pathlib import Path
import time
import uuid

import pyarrow as pa
import pyarrow.parquet as pq

from etl.common import ARTIFACTS, ROOT, ch_connect, save_json, staging_connect, utc_now
from oulad.download import OULAD_CITATION, OULAD_DOI, OULAD_LICENSE, ensure_oulad_raw
from oulad.validate import OULAD_TABLES, validate_oulad

RAW_COPY_MAP = (
    ("courses.csv", "oulad_raw.courses", ()),
    ("assessments.csv", "oulad_raw.assessments", ("date",)),
    ("vle.csv", "oulad_raw.vle", ("week_from", "week_to")),
    ("studentInfo.csv", "oulad_raw.student_info", ("imd_band",)),
    (
        "studentRegistration.csv",
        "oulad_raw.student_registration",
        ("date_registration", "date_unregistration"),
    ),
    ("studentAssessment.csv", "oulad_raw.student_assessment", ("score",)),
    ("studentVle.csv", "oulad_raw.student_vle", ()),
)

OULAD_EXPORT_TABLES = (
    "dim_oulad_course",
    "mart_oulad_early_engagement",
    "mart_oulad_late_submissions",
    "mart_oulad_module_outcomes",
    "mart_oulad_weekly_signal",
)


def _statements(path):
    return [sql.strip() for sql in path.read_text(encoding="utf-8").split(";") if sql.strip()]


def _load_raw_postgres(pg, csv_paths):
    print("[oulad] Provisioning PostgreSQL schemas oulad_raw and oulad_silver...", flush=True)
    with pg, pg.cursor() as cur:
        cur.execute((ROOT / "dw/ddl/oulad_postgres.sql").read_text(encoding="utf-8"))
        cur.execute(
            """TRUNCATE TABLE
                oulad_raw.student_vle,
                oulad_raw.student_assessment,
                oulad_raw.student_registration,
                oulad_raw.student_info,
                oulad_raw.vle,
                oulad_raw.assessments,
                oulad_raw.courses"""
        )
        for filename, table, force_null_cols in RAW_COPY_MAP:
            path = csv_paths[filename]
            print(f"[oulad] Streaming {filename} -> {table}...", flush=True)
            force_clause = f", FORCE_NULL ({', '.join(force_null_cols)})" if force_null_cols else ""
            with path.open("r", encoding="utf-8") as handle:
                cur.copy_expert(
                    f"COPY {table} FROM STDIN WITH (FORMAT CSV, HEADER TRUE, NULL ''{force_clause})",
                    handle,
                )
        cur.execute("SELECT count(*) FROM oulad_raw.student_vle")
        vle_rows = cur.fetchone()[0]
    print(f"[oulad] Raw load complete ({vle_rows:,} student_vle interactions).", flush=True)
    return vle_rows


def _build_silver_postgres(pg):
    print("[oulad] Building cleaned oulad_silver tables in PostgreSQL...", flush=True)
    with pg, pg.cursor() as cur:
        cur.execute(
            """TRUNCATE TABLE
                oulad_silver.student_vle_weekly,
                oulad_silver.student_assessments,
                oulad_silver.student_registrations,
                oulad_silver.vle,
                oulad_silver.assessments,
                oulad_silver.courses"""
        )
        cur.execute(
            """INSERT INTO oulad_silver.courses (code_module, code_presentation, module_presentation_length)
            SELECT trim(code_module), trim(code_presentation), module_presentation_length
            FROM oulad_raw.courses"""
        )
        cur.execute(
            """INSERT INTO oulad_silver.assessments
                (id_assessment, code_module, code_presentation, assessment_type, due_date, weight)
            SELECT id_assessment, trim(code_module), trim(code_presentation), trim(assessment_type), date, weight
            FROM oulad_raw.assessments"""
        )
        cur.execute(
            """INSERT INTO oulad_silver.vle
                (id_site, code_module, code_presentation, activity_type, week_from, week_to)
            SELECT id_site, trim(code_module), trim(code_presentation), trim(activity_type), week_from, week_to
            FROM oulad_raw.vle"""
        )
        cur.execute(
            """INSERT INTO oulad_silver.student_registrations (
                code_module, code_presentation, id_student, gender, region,
                highest_education, imd_band, age_band, num_of_prev_attempts,
                studied_credits, disability, final_result, date_registration,
                date_unregistration, unregistration_week, is_withdrawn, is_completed
            )
            SELECT
                trim(si.code_module),
                trim(si.code_presentation),
                si.id_student,
                trim(si.gender),
                trim(si.region),
                trim(si.highest_education),
                coalesce(nullif(trim(si.imd_band), ''), 'Unknown'),
                trim(si.age_band),
                si.num_of_prev_attempts,
                si.studied_credits,
                trim(si.disability),
                trim(si.final_result),
                sr.date_registration,
                sr.date_unregistration,
                CASE
                    WHEN sr.date_unregistration IS NULL THEN NULL
                    WHEN sr.date_unregistration >= 0 THEN (sr.date_unregistration / 7) + 1
                    ELSE floor(sr.date_unregistration / 7.0)::integer
                END,
                CASE WHEN trim(si.final_result) = 'Withdrawn' THEN 1 ELSE 0 END,
                CASE WHEN trim(si.final_result) IN ('Pass', 'Distinction') THEN 1 ELSE 0 END
            FROM oulad_raw.student_info si
            JOIN oulad_raw.student_registration sr
              USING (code_module, code_presentation, id_student)"""
        )
        cur.execute(
            """INSERT INTO oulad_silver.student_assessments (
                id_assessment, id_student, code_module, code_presentation,
                assessment_type, due_date, weight, date_submitted, is_banked,
                score, days_late, is_late, timeliness_bucket, is_passed
            )
            SELECT
                sa.id_assessment,
                sa.id_student,
                a.code_module,
                a.code_presentation,
                a.assessment_type,
                a.due_date,
                a.weight,
                sa.date_submitted,
                sa.is_banked::smallint,
                sa.score,
                CASE
                    WHEN a.due_date IS NOT NULL AND sa.is_banked = 0 THEN sa.date_submitted - a.due_date
                    ELSE NULL
                END,
                CASE
                    WHEN a.due_date IS NOT NULL AND sa.is_banked = 0 AND sa.date_submitted > a.due_date THEN 1
                    ELSE 0
                END,
                CASE
                    WHEN sa.is_banked = 1 THEN 'Banked'
                    WHEN a.due_date IS NULL THEN 'No due date'
                    WHEN sa.date_submitted < a.due_date THEN 'Early'
                    WHEN sa.date_submitted = a.due_date THEN 'On time'
                    WHEN sa.date_submitted - a.due_date BETWEEN 1 AND 3 THEN '1-3d late'
                    WHEN sa.date_submitted - a.due_date BETWEEN 4 AND 7 THEN '4-7d late'
                    ELSE '>7d late'
                END,
                CASE
                    WHEN sa.score IS NULL THEN NULL
                    WHEN sa.score >= 40.0 THEN 1
                    ELSE 0
                END
            FROM oulad_raw.student_assessment sa
            JOIN oulad_silver.assessments a USING (id_assessment)"""
        )
        cur.execute(
            """INSERT INTO oulad_silver.student_vle_weekly (
                code_module, code_presentation, id_student, study_week,
                total_clicks, interaction_events, active_days, distinct_sites
            )
            SELECT
                trim(code_module),
                trim(code_presentation),
                id_student,
                CASE
                    WHEN date >= 0 THEN (date / 7) + 1
                    ELSE floor(date / 7.0)::integer
                END AS study_week,
                sum(sum_click)::bigint,
                count(*)::integer,
                count(DISTINCT date)::integer,
                count(DISTINCT id_site)::integer
            FROM oulad_raw.student_vle
            GROUP BY 1, 2, 3, 4"""
        )


def _build_gold_clickhouse(ch):
    print("[oulad] Building ClickHouse gold_oulad_build tables and analytical marts...", flush=True)
    ch.command("DROP DATABASE IF EXISTS gold_oulad_build SYNC")
    ch.command("DROP DATABASE IF EXISTS oulad_bridge SYNC")
    try:
        for sql in _statements(ROOT / "dw/ddl/oulad_clickhouse.sql"):
            ch.command(sql)

        ch.command("CREATE DATABASE oulad_bridge")
        for table in (
            "courses",
            "student_registrations",
            "student_assessments",
            "student_vle_weekly",
        ):
            ch.command(
                f"""CREATE TABLE oulad_bridge.{table}
                ENGINE = PostgreSQL(%(host)s, 'dwh_staging', %(table)s, %(user)s, %(password)s, 'oulad_silver')""",
                parameters=dict(
                    host=os.environ["PGHOST"] + ":5432",
                    table=table,
                    user="learning_stage",
                    password=os.environ["PG_STAGE_PASSWORD"],
                ),
            )

        ch.command(
            """INSERT INTO gold_oulad_build.dim_oulad_course
            SELECT code_module, code_presentation, module_presentation_length
            FROM oulad_bridge.courses"""
        )
        ch.command(
            """INSERT INTO gold_oulad_build.dim_oulad_student
            SELECT
                code_module, code_presentation, id_student, gender, region,
                highest_education, imd_band, age_band, num_of_prev_attempts,
                studied_credits, disability, final_result, date_registration,
                date_unregistration, unregistration_week, is_withdrawn, is_completed
            FROM oulad_bridge.student_registrations"""
        )
        ch.command(
            """INSERT INTO gold_oulad_build.fact_oulad_weekly_engagement
            SELECT
                code_module, code_presentation, id_student, study_week,
                total_clicks, interaction_events, active_days, distinct_sites
            FROM oulad_bridge.student_vle_weekly"""
        )
        ch.command(
            """INSERT INTO gold_oulad_build.fact_oulad_assessments
            SELECT
                id_assessment, id_student, code_module, code_presentation,
                assessment_type, due_date, weight, date_submitted, is_banked,
                score, days_late, is_late, timeliness_bucket, is_passed
            FROM oulad_bridge.student_assessments"""
        )

        # Mart 1: Early engagement (weeks 1-4) + lateness flags at student-module grain
        ch.command(
            """INSERT INTO gold_oulad_build.mart_oulad_early_engagement
            WITH vle_student AS (
                SELECT
                    code_module,
                    code_presentation,
                    id_student,
                    sumIf(total_clicks, study_week < 1) AS clicks_pre_course,
                    sumIf(total_clicks, study_week BETWEEN 1 AND 2) AS clicks_w1_2,
                    sumIf(total_clicks, study_week BETWEEN 1 AND 4) AS clicks_w1_4,
                    sumIf(active_days, study_week BETWEEN 1 AND 4) AS active_days_w1_4,
                    sum(total_clicks) AS total_clicks_all
                FROM gold_oulad_build.fact_oulad_weekly_engagement
                GROUP BY code_module, code_presentation, id_student
            ),
            assess_student AS (
                SELECT
                    code_module,
                    code_presentation,
                    id_student,
                    count() AS submitted_assessments,
                    sum(is_late) AS late_submissions,
                    avg(score) AS avg_assessment_score
                FROM gold_oulad_build.fact_oulad_assessments
                GROUP BY code_module, code_presentation, id_student
            ),
            joined AS (
                SELECT
                    s.code_module AS code_module,
                    s.code_presentation AS code_presentation,
                    s.id_student AS id_student,
                    s.final_result AS final_result,
                    s.is_withdrawn AS is_withdrawn,
                    s.is_completed AS is_completed,
                    s.date_unregistration AS date_unregistration,
                    s.unregistration_week AS unregistration_week,
                    toInt64(coalesce(v.clicks_pre_course, 0)) AS clicks_pre_course,
                    toInt64(coalesce(v.clicks_w1_2, 0)) AS clicks_w1_2,
                    toInt64(coalesce(v.clicks_w1_4, 0)) AS clicks_w1_4,
                    toInt32(coalesce(v.active_days_w1_4, 0)) AS active_days_w1_4,
                    toInt64(coalesce(v.total_clicks_all, 0)) AS total_clicks_all,
                    toInt32(coalesce(a.submitted_assessments, 0)) AS submitted_assessments,
                    toInt32(coalesce(a.late_submissions, 0)) AS late_submissions,
                    toUInt8(coalesce(a.late_submissions, 0) > 0) AS has_late_submission,
                    a.avg_assessment_score AS avg_assessment_score
                FROM gold_oulad_build.dim_oulad_student s
                LEFT JOIN vle_student v USING (code_module, code_presentation, id_student)
                LEFT JOIN assess_student a USING (code_module, code_presentation, id_student)
            ),
            thresholds AS (
                SELECT
                    code_module,
                    code_presentation,
                    quantileExactIf(0.25)(clicks_w1_4, clicks_w1_4 > 0) AS q25,
                    quantileExactIf(0.50)(clicks_w1_4, clicks_w1_4 > 0) AS q50,
                    quantileExactIf(0.75)(clicks_w1_4, clicks_w1_4 > 0) AS q75
                FROM joined
                GROUP BY code_module, code_presentation
            )
            SELECT
                j.code_module,
                j.code_presentation,
                j.id_student,
                j.final_result,
                j.is_withdrawn,
                j.is_completed,
                j.date_unregistration,
                j.unregistration_week,
                j.clicks_pre_course,
                j.clicks_w1_2,
                j.clicks_w1_4,
                j.active_days_w1_4,
                j.total_clicks_all,
                multiIf(
                    j.clicks_w1_4 <= 0, 'Zero clicks',
                    j.clicks_w1_4 <= t.q25, 'Low (Q1)',
                    j.clicks_w1_4 <= t.q50, 'Moderate (Q2)',
                    j.clicks_w1_4 <= t.q75, 'High (Q3)',
                    'Very High (Q4)'
                ) AS engagement_tier,
                j.submitted_assessments,
                j.late_submissions,
                j.has_late_submission,
                j.avg_assessment_score
            FROM joined j
            JOIN thresholds t USING (code_module, code_presentation)"""
        )

        # Mart 2: Assessment timeliness vs outcomes
        ch.command(
            """INSERT INTO gold_oulad_build.mart_oulad_late_submissions
            SELECT
                f.code_module,
                f.code_presentation,
                f.assessment_type,
                f.timeliness_bucket,
                coalesce(s.final_result, 'Unknown') AS final_result,
                count() AS submissions,
                uniqExact(f.id_student) AS distinct_students,
                avg(f.score) AS avg_score,
                avg(toFloat64(f.days_late)) AS avg_days_late
            FROM gold_oulad_build.fact_oulad_assessments f
            LEFT JOIN gold_oulad_build.dim_oulad_student s
              USING (code_module, code_presentation, id_student)
            GROUP BY
                f.code_module,
                f.code_presentation,
                f.assessment_type,
                f.timeliness_bucket,
                final_result"""
        )

        # Mart 3: Module presentation outcomes
        ch.command(
            """INSERT INTO gold_oulad_build.mart_oulad_module_outcomes
            WITH assess_mod AS (
                SELECT
                    code_module,
                    code_presentation,
                    count() AS submitted_assessments,
                    round(100.0 * countIf(is_late = 1) / nullIf(countIf(due_date IS NOT NULL AND is_banked = 0), 0), 2) AS late_submission_pct
                FROM gold_oulad_build.fact_oulad_assessments
                GROUP BY code_module, code_presentation
            )
            SELECT
                e.code_module,
                e.code_presentation,
                c.module_presentation_length,
                count() AS students,
                countIf(e.final_result = 'Withdrawn') AS withdrawn,
                countIf(e.final_result = 'Fail') AS failed,
                countIf(e.final_result = 'Pass') AS passed,
                countIf(e.final_result = 'Distinction') AS distinction,
                round(100.0 * withdrawn / count(), 2) AS withdrawal_pct,
                round(100.0 * failed / count(), 2) AS fail_pct,
                round(100.0 * (passed + distinction) / count(), 2) AS completion_pct,
                round(medianExact(e.clicks_w1_4), 1) AS median_clicks_w1_4,
                round(avg(e.clicks_w1_4), 1) AS avg_clicks_w1_4,
                sum(e.total_clicks_all) AS total_vle_clicks,
                coalesce(a.submitted_assessments, 0) AS submitted_assessments,
                coalesce(a.late_submission_pct, 0.0) AS late_submission_pct
            FROM gold_oulad_build.mart_oulad_early_engagement e
            JOIN gold_oulad_build.dim_oulad_course c USING (code_module, code_presentation)
            LEFT JOIN assess_mod a USING (code_module, code_presentation)
            GROUP BY
                e.code_module,
                e.code_presentation,
                c.module_presentation_length,
                a.submitted_assessments,
                a.late_submission_pct"""
        )

        # Mart 4: Weekly early-warning intervention signal (cutoff weeks 1..12)
        totals_by_mod = {
            row[0]: int(row[1])
            for row in ch.query(
                "SELECT code_module, sum(is_withdrawn) FROM gold_oulad_build.dim_oulad_student GROUP BY code_module"
            ).result_rows
        }
        totals_all = sum(totals_by_mod.values())

        for week in range(1, 13):
            ch.command(
                """INSERT INTO gold_oulad_build.mart_oulad_weekly_signal
                WITH per_student AS (
                    SELECT
                        s.code_module AS code_module,
                        s.code_presentation AS code_presentation,
                        s.id_student AS id_student,
                        s.is_withdrawn AS is_withdrawn,
                        toInt64(sumIf(f.total_clicks, f.study_week BETWEEN 1 AND %(week)s)) AS cum_clicks
                    FROM gold_oulad_build.dim_oulad_student s
                    LEFT JOIN gold_oulad_build.fact_oulad_weekly_engagement f
                      USING (code_module, code_presentation, id_student)
                    WHERE s.date_unregistration IS NULL OR s.date_unregistration >= %(day_cutoff)s
                    GROUP BY
                        s.code_module,
                        s.code_presentation,
                        s.id_student,
                        s.is_withdrawn
                ),
                cutoffs AS (
                    SELECT
                        code_module,
                        code_presentation,
                        quantileExact(0.25)(cum_clicks) AS q25
                    FROM per_student
                    GROUP BY code_module, code_presentation
                ),
                tagged AS (
                    SELECT
                        p.code_module AS code_module,
                        p.is_withdrawn AS is_withdrawn,
                        if(p.cum_clicks <= c.q25, 1, 0) AS is_low
                    FROM per_student p
                    JOIN cutoffs c USING (code_module, code_presentation)
                ),
                by_mod AS (
                    SELECT
                        code_module,
                        %(week)s AS cutoff_week,
                        count() AS active_students,
                        countIf(is_low = 1) AS low_engagement_students,
                        countIf(is_low = 1 AND is_withdrawn = 1) AS low_engagement_withdrawn,
                        round(100.0 * low_engagement_withdrawn / nullIf(low_engagement_students, 0), 2) AS low_engagement_withdrawal_pct,
                        countIf(is_low = 0) AS rest_students,
                        countIf(is_low = 0 AND is_withdrawn = 1) AS rest_withdrawn,
                        round(100.0 * rest_withdrawn / nullIf(rest_students, 0), 2) AS rest_withdrawal_pct,
                        round(
                            (100.0 * low_engagement_withdrawn / nullIf(low_engagement_students, 0))
                            / nullIf(100.0 * rest_withdrawn / nullIf(rest_students, 0), 0),
                            2
                        ) AS risk_ratio,
                        sum(is_withdrawn) AS preventable_withdrawals
                    FROM tagged
                    GROUP BY code_module
                )
                SELECT
                    code_module,
                    cutoff_week,
                    active_students,
                    low_engagement_students,
                    low_engagement_withdrawn,
                    low_engagement_withdrawal_pct,
                    rest_students,
                    rest_withdrawn,
                    rest_withdrawal_pct,
                    risk_ratio,
                    preventable_withdrawals,
                    transform(code_module, %(mods)s, %(totals)s, 0) AS total_withdrawals,
                    round(100.0 * preventable_withdrawals / nullIf(total_withdrawals, 0), 2) AS preventable_share_pct
                FROM by_mod
                UNION ALL
                SELECT
                    'ALL' AS code_module,
                    %(week)s AS cutoff_week,
                    count() AS active_students,
                    countIf(is_low = 1) AS low_engagement_students,
                    countIf(is_low = 1 AND is_withdrawn = 1) AS low_engagement_withdrawn,
                    round(100.0 * countIf(is_low = 1 AND is_withdrawn = 1) / nullIf(countIf(is_low = 1), 0), 2),
                    countIf(is_low = 0) AS rest_students,
                    countIf(is_low = 0 AND is_withdrawn = 1) AS rest_withdrawn,
                    round(100.0 * countIf(is_low = 0 AND is_withdrawn = 1) / nullIf(countIf(is_low = 0), 0), 2),
                    round(
                        (100.0 * countIf(is_low = 1 AND is_withdrawn = 1) / nullIf(countIf(is_low = 1), 0))
                        / nullIf(100.0 * countIf(is_low = 0 AND is_withdrawn = 1) / nullIf(countIf(is_low = 0), 0), 0),
                        2
                    ),
                    sum(is_withdrawn) AS preventable_withdrawals,
                    %(totals_all)s AS total_withdrawals,
                    round(100.0 * sum(is_withdrawn) / nullIf(%(totals_all)s, 0), 2)
                FROM tagged""",
                parameters=dict(
                    week=week,
                    day_cutoff=week * 7,
                    mods=list(totals_by_mod.keys()),
                    totals=list(totals_by_mod.values()),
                    totals_all=totals_all,
                ),
            )
    finally:
        ch.command("DROP DATABASE IF EXISTS oulad_bridge SYNC")


def _publish_oulad(ch):
    ch.command("CREATE DATABASE IF NOT EXISTS gold_oulad")
    existing = {
        row[0]
        for row in ch.query(
            "SELECT name FROM system.tables WHERE database = 'gold_oulad'"
        ).result_rows
    }
    for name in OULAD_TABLES:
        if name in existing:
            ch.command(f"EXCHANGE TABLES gold_oulad.{name} AND gold_oulad_build.{name}")
        else:
            ch.command(f"RENAME TABLE gold_oulad_build.{name} TO gold_oulad.{name}")
    ch.command("DROP DATABASE IF EXISTS gold_oulad_build SYNC")


def _compute_insights(ch):
    early_tiers = ch.query(
        """SELECT
            engagement_tier,
            count() AS students,
            sum(is_withdrawn) AS withdrawn,
            countIf(final_result = 'Fail') AS failed,
            countIf(final_result IN ('Pass', 'Distinction')) AS completed,
            round(100.0 * sum(is_withdrawn) / count(), 2) AS withdrawal_pct,
            round(100.0 * countIf(final_result IN ('Pass', 'Distinction')) / count(), 2) AS completion_pct,
            round(avg(clicks_w1_4), 1) AS avg_clicks_w1_4
        FROM gold_oulad.mart_oulad_early_engagement
        GROUP BY engagement_tier
        ORDER BY transform(engagement_tier, ['Zero clicks', 'Low (Q1)', 'Moderate (Q2)', 'High (Q3)', 'Very High (Q4)'], [1, 2, 3, 4, 5], 99)"""
    )
    lateness_student = ch.query(
        """SELECT
            if(has_late_submission = 1, 'With >=1 late submission', 'No late submissions') AS group_name,
            count() AS students,
            countIf(final_result = 'Fail') AS failed,
            countIf(final_result = 'Withdrawn') AS withdrawn,
            countIf(final_result IN ('Pass', 'Distinction')) AS completed,
            round(100.0 * countIf(final_result = 'Fail') / count(), 2) AS fail_pct,
            round(100.0 * countIf(final_result = 'Withdrawn') / count(), 2) AS withdrawal_pct,
            round(100.0 * countIf(final_result IN ('Pass', 'Distinction')) / count(), 2) AS completion_pct,
            round(avg(avg_assessment_score), 2) AS avg_score
        FROM gold_oulad.mart_oulad_early_engagement
        WHERE submitted_assessments > 0
        GROUP BY has_late_submission
        ORDER BY has_late_submission"""
    )
    lateness_buckets = ch.query(
        """SELECT
            timeliness_bucket,
            sum(submissions) AS submission_count,
            round(100.0 * sumIf(submissions, final_result = 'Fail') / sum(submissions), 2) AS fail_share_pct,
            round(100.0 * sumIf(submissions, final_result = 'Withdrawn') / sum(submissions), 2) AS withdrawn_share_pct,
            round(
                sum(if(avg_score IS NOT NULL, avg_score * submissions, 0.0))
                / nullIf(sumIf(submissions, avg_score IS NOT NULL), 0),
                2
            ) AS weighted_avg_score
        FROM gold_oulad.mart_oulad_late_submissions
        WHERE timeliness_bucket IN ('Early', 'On time', '1-3d late', '4-7d late', '>7d late')
        GROUP BY timeliness_bucket
        ORDER BY transform(timeliness_bucket, ['Early', 'On time', '1-3d late', '4-7d late', '>7d late'], [1, 2, 3, 4, 5], 99)"""
    )
    modules = ch.query(
        """SELECT
            code_module,
            count() AS presentations,
            sum(students) AS total_students,
            sum(withdrawn) AS total_withdrawn,
            sum(failed) AS total_failed,
            sum(passed + distinction) AS total_completed,
            round(100.0 * sum(withdrawn) / sum(students), 2) AS withdrawal_pct,
            round(100.0 * sum(failed) / sum(students), 2) AS fail_pct,
            round(100.0 * sum(passed + distinction) / sum(students), 2) AS completion_pct,
            round(avg(median_clicks_w1_4), 1) AS avg_median_clicks_w1_4,
            round(avg(late_submission_pct), 2) AS avg_late_submission_pct
        FROM gold_oulad.mart_oulad_module_outcomes
        GROUP BY code_module
        ORDER BY withdrawal_pct DESC"""
    )
    weekly = ch.query(
        """SELECT
            cutoff_week, active_students, low_engagement_students, low_engagement_withdrawn,
            low_engagement_withdrawal_pct, rest_students, rest_withdrawn, rest_withdrawal_pct,
            risk_ratio, preventable_withdrawals, total_withdrawals, preventable_share_pct
        FROM gold_oulad.mart_oulad_weekly_signal
        WHERE code_module = 'ALL'
        ORDER BY cutoff_week"""
    )
    overview = ch.query(
        """SELECT
            count() AS registrations,
            uniqExact(id_student) AS distinct_students,
            sum(is_withdrawn) AS withdrawn,
            countIf(final_result = 'Fail') AS failed,
            countIf(final_result IN ('Pass', 'Distinction')) AS completed,
            sum(total_clicks_all) AS total_clicks,
            sum(submitted_assessments) AS total_assessments
        FROM gold_oulad.mart_oulad_early_engagement"""
    ).first_row
    return {
        "license": OULAD_LICENSE,
        "doi": OULAD_DOI,
        "citation": OULAD_CITATION,
        "overview": {
            "registrations": int(overview[0]),
            "distinct_students": int(overview[1]),
            "withdrawn": int(overview[2]),
            "failed": int(overview[3]),
            "completed": int(overview[4]),
            "overall_withdrawal_pct": round(100.0 * overview[2] / overview[0], 2),
            "overall_fail_pct": round(100.0 * overview[3] / overview[0], 2),
            "overall_completion_pct": round(100.0 * overview[4] / overview[0], 2),
            "total_clicks": int(overview[5]),
            "total_assessments": int(overview[6]),
        },
        "early_engagement_tiers": [
            dict(zip(early_tiers.column_names, row)) for row in early_tiers.result_rows
        ],
        "lateness_by_student": [
            dict(zip(lateness_student.column_names, row)) for row in lateness_student.result_rows
        ],
        "lateness_buckets": [
            dict(zip(lateness_buckets.column_names, row)) for row in lateness_buckets.result_rows
        ],
        "module_summary": [dict(zip(modules.column_names, row)) for row in modules.result_rows],
        "weekly_signal": [dict(zip(weekly.column_names, row)) for row in weekly.result_rows],
    }


def export_oulad_parquet(ch, export_dir, manifest, quality_report):
    target = Path(export_dir)
    target.mkdir(parents=True, exist_ok=True)
    files = {}
    for table in OULAD_EXPORT_TABLES:
        frame = ch.query_df(f"SELECT * FROM gold_oulad.{table}")
        arrow_table = pa.Table.from_pandas(frame, preserve_index=False)
        out_path = target / f"{table}.parquet"
        pq.write_table(arrow_table, out_path, compression="zstd")
        files[out_path.name] = dict(rows=len(frame), bytes=out_path.stat().st_size)

    (target / "oulad_manifest.json").write_text(
        json.dumps(manifest, indent=2, default=str), encoding="utf-8"
    )
    (target / "oulad_quality.json").write_text(
        json.dumps(quality_report, indent=2, default=str), encoding="utf-8"
    )
    total_mb = round(sum(item["bytes"] for item in files.values()) / (1024 * 1024), 2)
    print(f"[oulad] Exported Parquet snapshot to {target} ({total_mb} MiB).", flush=True)
    return files


def run_oulad(raw_dir=None, skip_download=False, export_parquet=None):
    started = time.perf_counter()
    run_id = uuid.uuid4().hex
    raw_path = Path(raw_dir) if raw_dir else (ARTIFACTS / "oulad" / "raw")
    csv_paths = ensure_oulad_raw(raw_path, skip_download=skip_download)
    with closing(staging_connect()) as pg, closing(ch_connect()) as ch:
        raw_vle_rows = _load_raw_postgres(pg, csv_paths)
        _build_silver_postgres(pg)
        _build_gold_clickhouse(ch)
        print("[oulad] Running fail-closed OULAD quality gate on gold_oulad_build...", flush=True)
        quality_report = validate_oulad(ch=ch, pg=pg, database="gold_oulad_build")
        print(
            f"[oulad] Quality gate passed ({quality_report['checks_passed']} checks). Publishing to gold_oulad...",
            flush=True,
        )
        _publish_oulad(ch)
        insights = _compute_insights(ch)
        save_json("oulad_insights.json", insights)
        manifest = dict(
            run_id=run_id,
            status="success",
            started_at=utc_now(),
            seconds=round(time.perf_counter() - started, 3),
            raw_vle_interactions=raw_vle_rows,
            quality_checks=quality_report["checks_passed"],
            tables={table: quality_report["fingerprints"][table][0] for table in OULAD_TABLES},
            license=OULAD_LICENSE,
            doi=OULAD_DOI,
            citation=OULAD_CITATION,
        )
        save_json("oulad_manifest.json", manifest)
        if export_parquet:
            export_oulad_parquet(ch, export_parquet, manifest, quality_report)
    print(f"[oulad] Completed run {run_id} in {manifest['seconds']} s.", flush=True)
    return manifest, quality_report, insights
