CREATE SCHEMA IF NOT EXISTS oulad_raw AUTHORIZATION learning_stage;
CREATE SCHEMA IF NOT EXISTS oulad_silver AUTHORIZATION learning_stage;

GRANT USAGE, CREATE ON SCHEMA oulad_raw TO learning_stage;
GRANT USAGE, CREATE ON SCHEMA oulad_silver TO learning_stage;

CREATE TABLE IF NOT EXISTS oulad_raw.courses (
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    module_presentation_length INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS oulad_raw.assessments (
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    id_assessment INTEGER NOT NULL,
    assessment_type TEXT NOT NULL,
    date INTEGER,
    weight DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS oulad_raw.vle (
    id_site INTEGER NOT NULL,
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    activity_type TEXT NOT NULL,
    week_from INTEGER,
    week_to INTEGER
);

CREATE TABLE IF NOT EXISTS oulad_raw.student_info (
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    id_student BIGINT NOT NULL,
    gender TEXT NOT NULL,
    region TEXT NOT NULL,
    highest_education TEXT NOT NULL,
    imd_band TEXT,
    age_band TEXT NOT NULL,
    num_of_prev_attempts INTEGER NOT NULL,
    studied_credits INTEGER NOT NULL,
    disability TEXT NOT NULL,
    final_result TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS oulad_raw.student_registration (
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    id_student BIGINT NOT NULL,
    date_registration INTEGER,
    date_unregistration INTEGER
);

CREATE TABLE IF NOT EXISTS oulad_raw.student_assessment (
    id_assessment INTEGER NOT NULL,
    id_student BIGINT NOT NULL,
    date_submitted INTEGER NOT NULL,
    is_banked INTEGER NOT NULL,
    score DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS oulad_raw.student_vle (
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    id_student BIGINT NOT NULL,
    id_site INTEGER NOT NULL,
    date INTEGER NOT NULL,
    sum_click BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS oulad_silver.courses (
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    module_presentation_length INTEGER NOT NULL,
    PRIMARY KEY (code_module, code_presentation)
);

CREATE TABLE IF NOT EXISTS oulad_silver.assessments (
    id_assessment INTEGER PRIMARY KEY,
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    assessment_type TEXT NOT NULL,
    due_date INTEGER,
    weight DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS oulad_silver.vle (
    id_site INTEGER PRIMARY KEY,
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    activity_type TEXT NOT NULL,
    week_from INTEGER,
    week_to INTEGER
);

CREATE TABLE IF NOT EXISTS oulad_silver.student_registrations (
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    id_student BIGINT NOT NULL,
    gender TEXT NOT NULL,
    region TEXT NOT NULL,
    highest_education TEXT NOT NULL,
    imd_band TEXT NOT NULL,
    age_band TEXT NOT NULL,
    num_of_prev_attempts INTEGER NOT NULL,
    studied_credits INTEGER NOT NULL,
    disability TEXT NOT NULL,
    final_result TEXT NOT NULL,
    date_registration INTEGER,
    date_unregistration INTEGER,
    unregistration_week INTEGER,
    is_withdrawn SMALLINT NOT NULL,
    is_completed SMALLINT NOT NULL,
    PRIMARY KEY (code_module, code_presentation, id_student)
);

CREATE TABLE IF NOT EXISTS oulad_silver.student_assessments (
    id_assessment INTEGER NOT NULL,
    id_student BIGINT NOT NULL,
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    assessment_type TEXT NOT NULL,
    due_date INTEGER,
    weight DOUBLE PRECISION NOT NULL,
    date_submitted INTEGER NOT NULL,
    is_banked SMALLINT NOT NULL,
    score DOUBLE PRECISION,
    days_late INTEGER,
    is_late SMALLINT NOT NULL,
    timeliness_bucket TEXT NOT NULL,
    is_passed SMALLINT,
    PRIMARY KEY (id_assessment, id_student)
);

CREATE TABLE IF NOT EXISTS oulad_silver.student_vle_weekly (
    code_module TEXT NOT NULL,
    code_presentation TEXT NOT NULL,
    id_student BIGINT NOT NULL,
    study_week INTEGER NOT NULL,
    total_clicks BIGINT NOT NULL,
    interaction_events INTEGER NOT NULL,
    active_days INTEGER NOT NULL,
    distinct_sites INTEGER NOT NULL,
    PRIMARY KEY (code_module, code_presentation, id_student, study_week)
);

GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA oulad_raw TO learning_stage;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA oulad_silver TO learning_stage;
