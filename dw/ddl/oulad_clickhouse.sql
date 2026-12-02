CREATE DATABASE IF NOT EXISTS gold_oulad_build;

CREATE TABLE gold_oulad_build.dim_oulad_course (
    code_module LowCardinality(String),
    code_presentation LowCardinality(String),
    module_presentation_length Int32
) ENGINE = MergeTree
ORDER BY (code_module, code_presentation);

CREATE TABLE gold_oulad_build.dim_oulad_student (
    code_module LowCardinality(String),
    code_presentation LowCardinality(String),
    id_student Int64,
    gender LowCardinality(String),
    region LowCardinality(String),
    highest_education LowCardinality(String),
    imd_band LowCardinality(String),
    age_band LowCardinality(String),
    num_of_prev_attempts Int32,
    studied_credits Int32,
    disability LowCardinality(String),
    final_result LowCardinality(String),
    date_registration Nullable(Int32),
    date_unregistration Nullable(Int32),
    unregistration_week Nullable(Int32),
    is_withdrawn UInt8,
    is_completed UInt8
) ENGINE = MergeTree
ORDER BY (code_module, code_presentation, id_student);

CREATE TABLE gold_oulad_build.fact_oulad_weekly_engagement (
    code_module LowCardinality(String),
    code_presentation LowCardinality(String),
    id_student Int64,
    study_week Int32,
    total_clicks Int64,
    interaction_events Int32,
    active_days Int32,
    distinct_sites Int32
) ENGINE = MergeTree
ORDER BY (code_module, code_presentation, id_student, study_week);

CREATE TABLE gold_oulad_build.fact_oulad_assessments (
    id_assessment Int32,
    id_student Int64,
    code_module LowCardinality(String),
    code_presentation LowCardinality(String),
    assessment_type LowCardinality(String),
    due_date Nullable(Int32),
    weight Float64,
    date_submitted Int32,
    is_banked UInt8,
    score Nullable(Float64),
    days_late Nullable(Int32),
    is_late UInt8,
    timeliness_bucket LowCardinality(String),
    is_passed Nullable(UInt8)
) ENGINE = MergeTree
ORDER BY (code_module, code_presentation, id_assessment, id_student);

CREATE TABLE gold_oulad_build.mart_oulad_early_engagement (
    code_module LowCardinality(String),
    code_presentation LowCardinality(String),
    id_student Int64,
    final_result LowCardinality(String),
    is_withdrawn UInt8,
    is_completed UInt8,
    date_unregistration Nullable(Int32),
    unregistration_week Nullable(Int32),
    clicks_pre_course Int64,
    clicks_w1_2 Int64,
    clicks_w1_4 Int64,
    active_days_w1_4 Int32,
    total_clicks_all Int64,
    engagement_tier LowCardinality(String),
    submitted_assessments Int32,
    late_submissions Int32,
    has_late_submission UInt8,
    avg_assessment_score Nullable(Float64)
) ENGINE = MergeTree
ORDER BY (code_module, code_presentation, engagement_tier, id_student);

CREATE TABLE gold_oulad_build.mart_oulad_late_submissions (
    code_module LowCardinality(String),
    code_presentation LowCardinality(String),
    assessment_type LowCardinality(String),
    timeliness_bucket LowCardinality(String),
    final_result LowCardinality(String),
    submissions Int64,
    distinct_students Int64,
    avg_score Nullable(Float64),
    avg_days_late Nullable(Float64)
) ENGINE = MergeTree
ORDER BY (code_module, code_presentation, assessment_type, timeliness_bucket, final_result);

CREATE TABLE gold_oulad_build.mart_oulad_module_outcomes (
    code_module LowCardinality(String),
    code_presentation LowCardinality(String),
    module_presentation_length Int32,
    students Int64,
    withdrawn Int64,
    failed Int64,
    passed Int64,
    distinction Int64,
    withdrawal_pct Float64,
    fail_pct Float64,
    completion_pct Float64,
    median_clicks_w1_4 Float64,
    avg_clicks_w1_4 Float64,
    total_vle_clicks Int64,
    submitted_assessments Int64,
    late_submission_pct Float64
) ENGINE = MergeTree
ORDER BY (withdrawal_pct, code_module, code_presentation);

CREATE TABLE gold_oulad_build.mart_oulad_weekly_signal (
    code_module LowCardinality(String),
    cutoff_week Int32,
    active_students Int64,
    low_engagement_students Int64,
    low_engagement_withdrawn Int64,
    low_engagement_withdrawal_pct Float64,
    rest_students Int64,
    rest_withdrawn Int64,
    rest_withdrawal_pct Float64,
    risk_ratio Float64,
    preventable_withdrawals Int64,
    total_withdrawals Int64,
    preventable_share_pct Float64
) ENGINE = MergeTree
ORDER BY (code_module, cutoff_week)
