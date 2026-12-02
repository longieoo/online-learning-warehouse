"""Fail-closed quality gate for the OULAD analytical marts."""

from contextlib import closing
import time
from etl.common import ch_connect, save_json, staging_connect, utc_now

OULAD_TABLES = (
    "dim_oulad_course",
    "dim_oulad_student",
    "fact_oulad_weekly_engagement",
    "fact_oulad_assessments",
    "mart_oulad_early_engagement",
    "mart_oulad_late_submissions",
    "mart_oulad_module_outcomes",
    "mart_oulad_weekly_signal",
)


def oulad_fingerprints(ch, database="gold_oulad"):
    if database not in ("gold_oulad", "gold_oulad_build"):
        raise ValueError("Fingerprint database must be gold_oulad or gold_oulad_build")
    result = {}
    for table in OULAD_TABLES:
        columns = [row[0] for row in ch.query(f"DESCRIBE TABLE {database}.{table}").result_rows]
        expr = "cityHash64(toJSONString(tuple(" + ",".join(columns) + ")))"
        row = ch.query(
            f"SELECT count(), sum({expr}), groupBitXor({expr}) FROM {database}.{table}"
        ).first_row
        result[table] = list(row)
    return result


def validate_oulad(ch=None, pg=None, database="gold_oulad_build"):
    if database not in ("gold_oulad", "gold_oulad_build"):
        raise ValueError("Validation database must be gold_oulad or gold_oulad_build")
    if ch is None:
        with closing(ch_connect()) as client:
            return validate_oulad(ch=client, pg=pg, database=database)
    if pg is None:
        with closing(staging_connect()) as conn:
            return validate_oulad(ch=ch, pg=conn, database=database)

    started = time.perf_counter()
    checks = []

    def check(name, actual, expected=0):
        passed = actual == expected
        checks.append(dict(name=name, actual=actual, expected=expected, passed=passed))
        if not passed:
            raise AssertionError(
                f"OULAD quality check failed — {name}: actual={actual}, expected={expected}"
            )

    def ch_scalar(sql):
        return ch.query(sql.replace("gold_oulad.", database + ".")).first_row[0]

    def pg_scalar(sql):
        with pg.cursor() as cur:
            cur.execute(sql)
            return cur.fetchone()[0]

    raw_courses = pg_scalar("SELECT count(*) FROM oulad_raw.courses")
    raw_students = pg_scalar("SELECT count(*) FROM oulad_raw.student_info")
    raw_regs = pg_scalar("SELECT count(*) FROM oulad_raw.student_registration")
    raw_sa = pg_scalar("SELECT count(*) FROM oulad_raw.student_assessment")
    raw_clicks = int(pg_scalar("SELECT coalesce(sum(sum_click), 0) FROM oulad_raw.student_vle"))

    silver_courses = pg_scalar("SELECT count(*) FROM oulad_silver.courses")
    silver_students = pg_scalar("SELECT count(*) FROM oulad_silver.student_registrations")
    silver_sa = pg_scalar("SELECT count(*) FROM oulad_silver.student_assessments")
    silver_weekly_rows = pg_scalar("SELECT count(*) FROM oulad_silver.student_vle_weekly")
    silver_clicks = int(
        pg_scalar("SELECT coalesce(sum(total_clicks), 0) FROM oulad_silver.student_vle_weekly")
    )

    # 1. Raw -> Silver parity and click conservation
    check("oulad.raw.nonempty_courses", raw_courses > 0, True)
    check("oulad.raw.student_info_matches_reg", raw_students, raw_regs)
    check("oulad.silver.courses_count", silver_courses, raw_courses)
    check("oulad.silver.students_count", silver_students, raw_students)
    check("oulad.silver.assessments_count", silver_sa, raw_sa)
    check("oulad.silver.click_conservation", silver_clicks, raw_clicks)

    # 2. Silver -> Gold parity
    check(
        "oulad.gold.dim_course_count",
        ch_scalar("SELECT count() FROM gold_oulad.dim_oulad_course"),
        silver_courses,
    )
    check(
        "oulad.gold.dim_student_count",
        ch_scalar("SELECT count() FROM gold_oulad.dim_oulad_student"),
        silver_students,
    )
    check(
        "oulad.gold.fact_assessments_count",
        ch_scalar("SELECT count() FROM gold_oulad.fact_oulad_assessments"),
        silver_sa,
    )
    check(
        "oulad.gold.fact_weekly_rows_count",
        ch_scalar("SELECT count() FROM gold_oulad.fact_oulad_weekly_engagement"),
        silver_weekly_rows,
    )
    check(
        "oulad.gold.click_conservation",
        int(ch_scalar("SELECT sum(total_clicks) FROM gold_oulad.fact_oulad_weekly_engagement")),
        raw_clicks,
    )

    # 3. Primary key uniqueness
    check(
        "oulad.gold.dim_course_unique",
        ch_scalar(
            "SELECT count() - uniqExact(code_module, code_presentation) FROM gold_oulad.dim_oulad_course"
        ),
    )
    check(
        "oulad.gold.dim_student_unique",
        ch_scalar(
            "SELECT count() - uniqExact(code_module, code_presentation, id_student) FROM gold_oulad.dim_oulad_student"
        ),
    )
    check(
        "oulad.gold.fact_weekly_unique",
        ch_scalar(
            "SELECT count() - uniqExact(code_module, code_presentation, id_student, study_week) FROM gold_oulad.fact_oulad_weekly_engagement"
        ),
    )
    check(
        "oulad.gold.fact_assessments_unique",
        ch_scalar(
            "SELECT count() - uniqExact(id_assessment, id_student) FROM gold_oulad.fact_oulad_assessments"
        ),
    )

    # 4. Domain & referential integrity
    check(
        "oulad.gold.final_result_domain",
        ch_scalar(
            "SELECT count() FROM gold_oulad.dim_oulad_student WHERE final_result NOT IN ('Pass', 'Fail', 'Withdrawn', 'Distinction')"
        ),
    )
    check(
        "oulad.gold.assessment_score_bounds",
        ch_scalar(
            "SELECT count() FROM gold_oulad.fact_oulad_assessments WHERE score IS NOT NULL AND (score < 0 OR score > 100)"
        ),
    )
    check(
        "oulad.gold.nonnegative_clicks",
        ch_scalar(
            "SELECT count() FROM gold_oulad.fact_oulad_weekly_engagement WHERE total_clicks < 0"
        ),
    )
    check(
        "oulad.gold.weekly_course_fk",
        ch_scalar(
            """SELECT count() FROM gold_oulad.fact_oulad_weekly_engagement f
            LEFT JOIN gold_oulad.dim_oulad_course c USING (code_module, code_presentation)
            WHERE c.code_module = ''"""
        ),
    )
    check(
        "oulad.gold.assessments_course_fk",
        ch_scalar(
            """SELECT count() FROM gold_oulad.fact_oulad_assessments f
            LEFT JOIN gold_oulad.dim_oulad_course c USING (code_module, code_presentation)
            WHERE c.code_module = ''"""
        ),
    )

    # 5. Analytical mart reconciliation
    check(
        "oulad.mart.early_engagement_student_count",
        ch_scalar("SELECT count() FROM gold_oulad.mart_oulad_early_engagement"),
        silver_students,
    )
    check(
        "oulad.mart.module_outcomes_count",
        ch_scalar("SELECT count() FROM gold_oulad.mart_oulad_module_outcomes"),
        silver_courses,
    )
    check(
        "oulad.mart.module_outcomes_student_sum",
        int(ch_scalar("SELECT sum(students) FROM gold_oulad.mart_oulad_module_outcomes")),
        silver_students,
    )
    check(
        "oulad.mart.late_submissions_sum",
        int(ch_scalar("SELECT sum(submissions) FROM gold_oulad.mart_oulad_late_submissions")),
        silver_sa,
    )
    check(
        "oulad.mart.weekly_signal_all_weeks",
        ch_scalar(
            "SELECT count() FROM gold_oulad.mart_oulad_weekly_signal WHERE code_module = 'ALL'"
        ),
        12,
    )

    fingerprints = oulad_fingerprints(ch, database=database)
    report = dict(
        status="success",
        checked_at=utc_now(),
        database=database,
        checks_passed=len(checks),
        seconds=round(time.perf_counter() - started, 3),
        raw_vle_interactions=int(pg_scalar("SELECT count(*) FROM oulad_raw.student_vle")),
        raw_total_clicks=raw_clicks,
        checks=checks,
        fingerprints=fingerprints,
    )
    save_json("oulad_quality.json", report)
    return report
