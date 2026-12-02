"""Source-backed analytics workspace for the local learning warehouse."""

import json
import logging
import os
import subprocess
import sys
from datetime import date
from html import escape
from itertools import count
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import streamlit as st
from demo.charts import (
    short_number,
    revenue_chart,
    ranked_chart,
    enrollment_chart,
    payment_mix,
    revenue_bridge,
    oulad_engagement_chart,
    oulad_lateness_chart,
    oulad_module_chart,
    oulad_weekly_signal_chart,
    METHOD_LABELS,
)
from demo.data import (
    backend_name,
    options,
    snapshot,
    operations_snapshot,
    detail,
    oulad_snapshot,
)
from demo.presentation import (
    metrics,
    card_title,
    empty,
    progress,
    ratio,
    percent,
    change,
    icon,
    csv_bytes,
)

ROOT = Path(__file__).resolve().parents[1]

PAGES = [
    "Overview",
    "Finance",
    "Learning",
    "Quizzes",
    "Markets",
    "OULAD Insights",
    "Quality & operations",
]
PAGE_DESCRIPTIONS = {
    "Overview": "Follow revenue, enrollment, and completion in one published snapshot.",
    "Finance": "Understand the path from original transaction value to net revenue.",
    "Learning": "Track enrollment cohorts and their current completion outcomes.",
    "Quizzes": "Compare assessment outcomes with attempt volume and study context.",
    "Markets": "Explore instructors and learner locations at payment time.",
    "OULAD Insights": "Explore real anonymized Open University cohorts (10.65M VLE interactions, CC BY 4.0).",
    "Quality & operations": "Inspect publication health, quarantined records, and pipeline history.",
}
_cards = count()


@contextmanager
def card():
    with st.container(border=True, key=f"card_{next(_cards)}"):
        st.markdown('<span class="card-anchor"></span>', unsafe_allow_html=True)
        yield


st.set_page_config(
    page_title="Learning Warehouse · Analytics",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="auto",
)
st.markdown(
    "<style>" + (ROOT / "demo/styles.css").read_text(encoding="utf-8") + "</style>",
    unsafe_allow_html=True,
)


@st.cache_data(ttl=60, show_spinner="Loading analytics…")
def load_data(run_id, start, end, categories):
    return snapshot(run_id, start, end, categories)


@st.cache_data(ttl=60, show_spinner="Loading detailed analysis…")
def load_detail(run_id, kind, start, end, categories):
    return detail(run_id, kind, start, end, categories)


@st.cache_data(ttl=10, show_spinner="Loading warehouse status…")
def load_operations(run_id):
    return operations_snapshot(run_id)


@st.cache_data(ttl=60, show_spinner="Loading OULAD analytical marts…")
def load_oulad():
    return oulad_snapshot()


def plot(figure, key):
    st.plotly_chart(
        figure,
        use_container_width=True,
        key=key,
        config={
            "displaylogo": False,
            "responsive": True,
            "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
        },
    )


def table(frame, key, renames=None):
    display = frame.rename(columns=renames or {})
    st.dataframe(
        display.style.format(precision=2, na_rep="—"),
        use_container_width=True,
        hide_index=True,
        height=min(380, 38 + len(display) * 35),
    )
    filename = f"{key}_{start.isoformat()}_{end.isoformat()}.csv"
    st.download_button(
        "Download CSV",
        csv_bytes(display),
        file_name=filename,
        mime="text/csv",
        key="export_" + key,
    )


def reset_filters():
    st.session_state["period"] = str(bounds[1].year)
    st.session_state["categories"] = categories
    st.session_state["custom_dates"] = (date(2022, 1, 1), date(2024, 12, 31))


with st.sidebar:
    st.markdown(
        '<div class="brand"><div class="brand-mark">'
        + icon("chart")
        + '</div><div><div class="brand-name">Learning Warehouse</div><div class="brand-sub">ANALYTICS WORKSPACE</div></div></div>',
        unsafe_allow_html=True,
    )
    st.markdown('<div class="nav-caption">EXPLORE</div>', unsafe_allow_html=True)
    page = st.radio("Navigation", PAGES, key="nav", label_visibility="collapsed")
    st.divider()
    st.markdown('<div class="nav-caption">DATA</div>', unsafe_allow_html=True)
    if st.button("↻  Refresh data", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

backend = backend_name()
try:
    manifest, categories, bounds = options()
except Exception:
    logging.exception("Dashboard publication discovery failed")
    st.title("The warehouse is not ready yet")
    st.info(
        "No published snapshot is available, or a pipeline is publishing. Refresh after the pipeline finishes."
    )
    st.stop()

source_label = "Parquet / DuckDB snapshot" if backend == "parquet" else "ClickHouse Gold"
with st.sidebar:
    published_at = pd.to_datetime(manifest["finished_at"], utc=True).strftime(
        "%d %b %Y · %H:%M UTC"
    )
    st.markdown(
        '<div class="sidebar-meta">Published snapshot<br><strong>'
        + published_at
        + "</strong><br><br>"
        + f"{sum(manifest['tables'].values()):,}"
        + " source rows in snapshot<br>Event calendar <strong>2022 – 2024</strong></div>",
        unsafe_allow_html=True,
    )
    st.divider()
    st.markdown(
        '<div class="sidebar-meta">Backend: <strong>'
        + escape(source_label)
        + "</strong><br>Currency VND · Time zone UTC</div>",
        unsafe_allow_html=True,
    )

st.markdown(
    '<div class="page-top"><div class="breadcrumb">Analytics <span style="padding:0 7px">/</span><b>'
    + escape(page)
    + '</b></div><div class="publish-tag"><span class="status-dot"></span>Validated · '
    + str(manifest["quality_checks"])
    + " checks</div></div>",
    unsafe_allow_html=True,
)
if backend == "parquet":
    st.markdown(
        '<div class="demo-banner"><b>Demo snapshot mode (Parquet + DuckDB)</b> — '
        "Serving a committed 25,000-enrollment synthetic Gold snapshot alongside the real "
        "10.65M-interaction OULAD marts. Run locally with Docker Compose for the full "
        "5.72M-row PostgreSQL → ClickHouse stack.</div>",
        unsafe_allow_html=True,
    )
st.title(page)
st.caption(PAGE_DESCRIPTIONS[page])

synthetic_filtered = page not in {"Quality & operations", "OULAD Insights"}

if "period" not in st.session_state:
    st.session_state["period"] = str(bounds[1].year)
if "categories" not in st.session_state:
    st.session_state["categories"] = categories
with st.container(key="filterbar"):
    st.markdown('<span class="filter-anchor"></span>', unsafe_allow_html=True)
    first, second, third = st.columns([1.25, 1.45, 0.65])
    with first:
        periods = [str(year) for year in range(bounds[1].year, 2021, -1)] + [
            "All time · 2022–2024",
            "Custom dates",
        ]
        period = st.selectbox(
            "Reporting period", periods, key="period", disabled=not synthetic_filtered
        )
    with second:
        selected = st.session_state["categories"]
        label = (
            "All categories"
            if len(selected) == len(categories)
            else (selected[0] if len(selected) == 1 else f"{len(selected)} categories")
        )
        st.caption("Course categories")
        with st.popover(label, use_container_width=True, disabled=not synthetic_filtered):
            st.multiselect("Course categories", categories, key="categories")
    with third:
        st.button("Reset", on_click=reset_filters, use_container_width=True)
    if period == "Custom dates" and synthetic_filtered:
        chosen = st.date_input(
            "Start date – end date",
            min_value=date(2022, 1, 1),
            max_value=date(2024, 12, 31),
            value=(date(2022, 1, 1), date(2024, 12, 31)),
            key="custom_dates",
        )
        if len(chosen) != 2:
            st.info("Select both a start date and an end date.")
            st.stop()
        start, end = chosen
    elif period.startswith("All time") or not synthetic_filtered:
        start, end = date(2022, 1, 1), date(2024, 12, 31)
    else:
        start, end = date(int(period), 1, 1), date(int(period), 12, 31)
        if int(period) == bounds[1].year:
            end = min(end, bounds[1])
selected_categories = st.session_state["categories"]
if not synthetic_filtered:
    start, end, selected_categories = date(2022, 1, 1), date(2024, 12, 31), categories
if not selected_categories:
    empty("Select at least one course category to start exploring.")
    st.stop()
if page == "Quality & operations":
    st.markdown(
        '<div class="scope-caption">Warehouse-wide status · Analytical filters do not apply to this page</div>',
        unsafe_allow_html=True,
    )
elif page == "OULAD Insights":
    st.markdown(
        '<div class="scope-caption">Real-world UK Open University dataset (CC BY 4.0) · Independent from 2022–2024 synthetic filters</div>',
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        '<div class="scope-caption">'
        + f"{start:%d %b %Y} — {end:%d %b %Y} · {len(selected_categories)} categories"
        + "</div>",
        unsafe_allow_html=True,
    )

try:
    if page == "Quality & operations":
        data = load_operations(manifest["run_id"])
    elif page == "OULAD Insights":
        data = load_oulad()
    else:
        data = load_data(manifest["run_id"], start, end, selected_categories)
except Exception:
    logging.exception("Dashboard snapshot failed")
    st.error(
        "This snapshot could not be loaded. Refresh after the pipeline finishes, or check service health."
    )
    st.stop()

prior = None
if synthetic_filtered:
    monthly = data["finance"].copy()
    funnel = data["funnel"].iloc[0]
    net = int(monthly.net_vnd.sum())
    gross = int(monthly.gross_vnd.sum())
    payments = int(monthly.payments.sum())
    completion = ratio(funnel.completed, funnel.enrolled)
    prior = data["baseline"]
    prior_rate = ratio(prior["completed"], prior["enrolled"]) if prior else None
    comparison_note = (
        "vs. same period in " + str(prior["start"].year) if prior else "Selected period"
    )


def headline():
    metrics(
        [
            dict(
                label="Net revenue",
                value=short_number(net, 2) + " VND",
                icon="money",
                delta=change(net, prior["net_vnd"]) if prior else None,
                note=comparison_note,
            ),
            dict(
                label="Payments",
                value=f"{payments:,}",
                icon="chart",
                delta=change(payments, prior["payments"]) if prior else None,
                note=comparison_note,
            ),
            dict(
                label="Enrollments",
                value=f"{int(funnel.enrolled):,}",
                icon="users",
                delta=change(funnel.enrolled, prior["enrolled"]) if prior else None,
                note=comparison_note,
            ),
            dict(
                label="Completion rate",
                value=percent(completion),
                icon="check",
                delta=change(completion, prior_rate, points=True)
                if completion is not None and prior_rate is not None
                else None,
                note="Enrollment cohort",
            ),
        ]
    )


if page == "Overview":
    headline()
    left, right = st.columns([1.65, 1], gap="medium")
    with left, card():
        title, control = st.columns([2.5, 1])
        with title:
            card_title("Revenue trend", "Net revenue and original transaction value")
        with control:
            grain = st.selectbox(
                "Time grouping",
                ["Month", "Quarter"],
                key="revenue_grain",
                label_visibility="collapsed",
            )
        if monthly.empty:
            empty()
        else:
            plot(revenue_chart(monthly, grain), "overview_revenue")
    with right, card():
        card_title(
            "Revenue by category",
            "Net revenue · VND",
            tag=f"{len(data['revenue_categories'])} categories",
        )
        if data["revenue_categories"].empty:
            empty()
        else:
            plot(
                ranked_chart(data["revenue_categories"], "net_vnd", "category", height=310),
                "overview_categories",
            )
    left, right = st.columns([1.65, 1], gap="medium")
    with left, card():
        card_title("Monthly enrollments", "Enrollments started in the selected period")
        if data["enrollment_trend"].empty:
            empty()
        else:
            plot(enrollment_chart(data["enrollment_trend"]), "overview_enrollments")
    with right, card():
        card_title("Payment methods", "Share of transaction count")
        if data["methods"].empty:
            empty()
        else:
            plot(payment_mix(data["methods"]), "overview_methods")

elif page == "Finance":
    metrics(
        [
            dict(
                label="Net revenue",
                value=short_number(net, 2) + " VND",
                icon="money",
                delta=change(net, prior["net_vnd"]) if prior else None,
                note=comparison_note,
            ),
            dict(
                label="Original transaction value",
                value=short_number(gross, 2) + " VND",
                icon="chart",
            ),
            dict(
                label="Discount rate",
                value=percent(ratio(monthly.discount_vnd.sum(), gross)),
                icon="money",
                note="Discounts / original value",
            ),
            dict(
                label="Refund rate",
                value=percent(ratio(monthly.refunds.sum(), payments)),
                icon="check",
                note="Refunded transactions / payments",
            ),
        ]
    )
    with card():
        card_title("Revenue over time", "VND · By payment date")
        if monthly.empty:
            empty()
        else:
            plot(revenue_chart(monthly), "finance_revenue")
    left, right = st.columns([1.55, 1], gap="medium")
    with left, card():
        card_title(
            "From original value to net revenue",
            "Refunds are attributed to the original payment date",
        )
        if monthly.empty:
            empty()
        else:
            plot(revenue_bridge(monthly), "finance_bridge")
    with right, card():
        card_title("Revenue by payment method", "Net revenue · VND")
        methods = data["methods"].copy()
        methods["method"] = methods.method_name.map(lambda name: METHOD_LABELS.get(name, name))
        if methods.empty:
            empty()
        else:
            plot(ranked_chart(methods, "net_vnd", "method", height=280), "finance_methods")
    with st.expander("Revenue details and export"):
        table(
            monthly,
            "revenue",
            {
                "month": "Month",
                "net_vnd": "Net revenue (VND)",
                "gross_vnd": "Original value (VND)",
                "discount_vnd": "Discounts (VND)",
                "refund_vnd": "Refunds (VND)",
                "payments": "Transactions",
                "refunds": "Refunded payments",
            },
        )

elif page == "Learning":
    metrics(
        [
            dict(
                label="Enrollments",
                value=f"{int(funnel.enrolled):,}",
                icon="users",
            ),
            dict(
                label="Started learning",
                value=percent(ratio(funnel.started, funnel.enrolled)),
                icon="book",
                note="At least one completed lesson",
            ),
            dict(
                label="Course completion",
                value=percent(completion),
                icon="check",
                note=f"{int(funnel.completed):,} completed enrollments",
            ),
            dict(
                label="Time to complete",
                value=f"{funnel.avg_days:.1f}" + " days" if pd.notna(funnel.avg_days) else "—",
                icon="clock",
                note="Average among completed enrollments",
            ),
        ]
    )
    st.caption(
        "The cohort includes enrollments started in the selected period. Completion reflects the current published snapshot, including completions after that period."
    )
    left, right = st.columns([1, 1], gap="medium")
    with left, card():
        card_title("Learning progression", "Enrollments at each stage")
        progress(
            [
                ("Enrollments", int(funnel.enrolled)),
                ("Started learning", int(funnel.started)),
                ("Completed", int(funnel.completed)),
            ]
        )
    with right, card():
        card_title("Completion by category", "Completed / enrolled · %")
        if data["courses"].empty:
            empty()
        else:
            plot(
                ranked_chart(
                    data["courses"].sort_values("completion_pct", ascending=False),
                    "completion_pct",
                    "category",
                    "percent",
                    height=255,
                ),
                "learning_completion",
            )
    with card():
        card_title("Enrollments by monthly cohort", "Bars show enrollment count")
        if data["enrollment_trend"].empty:
            empty()
        else:
            plot(enrollment_chart(data["enrollment_trend"]), "learning_trend")
    with st.expander("Learning outcomes"):
        table(
            data["courses"],
            "completions",
            {
                "category": "Category",
                "enrollments": "Enrollments",
                "completions": "Completed",
                "completion_pct": "Completed (%)",
            },
        )

elif page == "Quizzes":
    quiz = data["quiz"].copy()
    attempts = int(quiz.attempts.sum())
    metrics(
        [
            dict(label="Quiz attempts", value=f"{attempts:,}", icon="book"),
            dict(
                label="Pass rate",
                value=percent(ratio(quiz.passed.sum(), attempts)),
                icon="check",
                note="At least 70% correct",
            ),
            dict(
                label="Correct answer rate",
                value=percent(ratio(quiz.correct_answers.sum(), quiz.question_count.sum())),
                icon="chart",
                note="Total correct answers / total questions",
            ),
            dict(label="Quizzes with attempts", value=f"{len(quiz):,}", icon="users"),
        ]
    )
    with card():
        card_title(
            "Quizzes with the highest failure rate", "Ranked by failure rate, then attempt volume"
        )
        first, second, third = st.columns([1, 1, 1.5])
        with first:
            top = st.selectbox("Quizzes to show", [5, 10, 15], index=1, key="quiz_top")
        with second:
            maximum = max(1, int(quiz.attempts.max())) if not quiz.empty else 1
            st.session_state["quiz_min"] = min(
                max(1, int(st.session_state.get("quiz_min", 1))), maximum
            )
            minimum = st.number_input(
                "Minimum attempts",
                min_value=1,
                max_value=maximum,
                key="quiz_min",
            )
        with third:
            search = st.text_input(
                "Search quizzes", placeholder="Quiz ID or title", key="quiz_search"
            )
        filtered = quiz.loc[quiz.attempts >= minimum].copy()
        if search:
            filtered = filtered.loc[
                filtered.quiz_id.astype(str).str.contains(search, regex=False)
                | filtered.quiz_title.str.contains(search, case=False, regex=False)
            ]
        filtered["fail_pct"] = 100 - filtered.pass_pct
        difficult = (
            filtered.sort_values(
                ["fail_pct", "attempts", "quiz_id"], ascending=[False, False, True]
            )
            .head(top)
            .copy()
        )
        difficult["label"] = difficult.quiz_id.map(lambda value: f"Quiz {value}")
        if difficult.empty:
            empty("No quizzes match these filters.")
        else:
            plot(ranked_chart(difficult, "fail_pct", "label", "percent"), "exam_ranking")
    with st.expander("Quiz details and export"):
        table(
            filtered,
            "quizzes",
            {
                "quiz_id": "Quiz ID",
                "quiz_title": "Quiz title",
                "category": "Category",
                "attempts": "Attempts",
                "pass_pct": "Pass (%)",
                "fail_pct": "Fail (%)",
                "avg_score_pct": "Average score (%)",
                "duration_score_corr": "Duration–score correlation",
                "passed": "Passed attempts",
                "correct_answers": "Correct answers",
                "question_count": "Questions",
            },
        )
    with st.expander("Study time and quiz scores"):
        st.caption(
            "Includes enrollments with both completed lessons and quiz attempts in this period. Correlation does not establish causation; it is undefined when scores or durations do not vary."
        )
        if st.checkbox("Load correlation analysis", key="study_detail"):
            try:
                study = load_detail(manifest["run_id"], "study", start, end, selected_categories)
                table(
                    study,
                    "study_score_correlation",
                    {
                        "course_id": "Course ID",
                        "title": "Course",
                        "enrollments": "Enrollments",
                        "correlation": "Correlation",
                    },
                )
            except Exception:
                logging.exception("Study drilldown failed")
                st.error(
                    "The detailed analysis could not be loaded. Refresh the snapshot and try again."
                )

elif page == "Markets":
    cities = data["cities"]
    metrics(
        [
            dict(label="Net revenue", value=short_number(net, 2) + " VND", icon="money"),
            dict(label="Payments", value=f"{payments:,}", icon="chart"),
            dict(label="Cities with payments", value=str(len(cities)), icon="users"),
            dict(
                label="Leading city share",
                value=percent(ratio(cities.net_vnd.iloc[0], net)) if not cities.empty else "—",
                icon="chart",
                note=str(cities.city.iloc[0]) if not cities.empty else "No payments",
            ),
        ]
    )
    left, right = st.columns([1.3, 1], gap="medium")
    with left, card():
        card_title("Instructors by revenue", "Net revenue · VND")
        limit = st.selectbox("Instructors to show", [5, 10, 15], index=1, key="instructor_limit")
        instructors = data["instructors"].head(limit).copy()
        instructors["label"] = (
            instructors.apply(
                lambda row: f"{row.full_name} · #{row.instructor_id}"
                if instructors.full_name.duplicated(keep=False).loc[row.name]
                else row.full_name,
                axis=1,
            )
            if not instructors.empty
            else pd.Series(dtype=str)
        )
        if instructors.empty:
            empty()
        else:
            plot(ranked_chart(instructors, "net_vnd", "label"), "market_instructors")
    with right, card():
        card_title("Revenue by location", "Learner city at payment time")
        if cities.empty:
            empty()
        else:
            plot(ranked_chart(cities, "net_vnd", "city", height=365), "market_cities")
    with st.expander("Instructor and location details"):
        table(
            data["instructors"],
            "instructors",
            {
                "instructor_id": "Instructor ID",
                "full_name": "Instructor",
                "net_vnd": "Net revenue (VND)",
                "payments": "Transactions",
            },
        )
        table(
            cities,
            "locations",
            {"city": "City", "net_vnd": "Net revenue (VND)", "payments": "Transactions"},
        )
    with st.expander("Learner relocation and annual revenue"):
        st.caption(
            "Location follows learner history at payment time. Year-over-year change requires two complete consecutive calendar years and nonzero prior-year revenue."
        )
        if st.checkbox("Load relocation history", key="mover_detail"):
            try:
                movers = load_detail(
                    manifest["run_id"], "movers", start, end, selected_categories
                ).copy()
                previous_year = movers.groupby("city")["year"].shift()
                previous_revenue = movers.groupby("city")["net_vnd"].shift()
                movers["yoy_pct"] = [
                    (row.net_vnd / previous_revenue[index] - 1) * 100
                    if previous_year[index] == int(row.year) - 1
                    and previous_revenue[index] != 0
                    and start <= date(int(row.year) - 1, 1, 1)
                    and end >= date(int(row.year), 12, 31)
                    else None
                    for index, row in movers.iterrows()
                ]
                table(
                    movers,
                    "learner_relocations",
                    {
                        "city": "City",
                        "year": "Year",
                        "net_vnd": "Net revenue (VND)",
                        "yoy_pct": "YoY (%)",
                    },
                )
            except Exception:
                logging.exception("Mover drilldown failed")
                st.error(
                    "The location history could not be loaded. Refresh the snapshot and try again."
                )

elif page == "OULAD Insights":
    if data is None:
        empty(
            "OULAD marts are not loaded yet. Run `python cli.py oulad --export-parquet demo/snapshot/oulad` to ingest the real Open University dataset (10.65M VLE interactions)."
        )
    else:
        early = data["early"].copy()
        late = data["late"].copy()
        modules_df = data["modules"].copy()
        weekly_df = data["weekly"].copy()

        module_options = ["All modules"] + sorted(modules_df["code_module"].unique().tolist())
        chosen_module = st.selectbox("Course module", module_options, key="oulad_module")
        if chosen_module != "All modules":
            early_f = early.loc[early["code_module"] == chosen_module].copy()
            late_f = late.loc[late["code_module"] == chosen_module].copy()
            modules_f = modules_df.loc[modules_df["code_module"] == chosen_module].copy()
            weekly_f = weekly_df.loc[weekly_df["code_module"] == chosen_module].copy()
        else:
            early_f = early
            late_f = late
            modules_f = modules_df
            weekly_f = weekly_df.loc[weekly_df["code_module"] == "ALL"].copy()

        registrations = int(len(early_f))
        withdrawn_cnt = int(early_f["is_withdrawn"].sum()) if registrations else 0
        total_clicks = int(early_f["total_clicks_all"].sum()) if registrations else 0
        zero_df = early_f.loc[early_f["engagement_tier"] == "Zero clicks"]
        q4_df = early_f.loc[early_f["engagement_tier"] == "Very High (Q4)"]
        zero_w_pct = ratio(zero_df["is_withdrawn"].sum(), len(zero_df)) if len(zero_df) else None
        q4_w_pct = ratio(q4_df["is_withdrawn"].sum(), len(q4_df)) if len(q4_df) else None

        metrics(
            [
                dict(
                    label="Module registrations",
                    value=f"{registrations:,}",
                    icon="users",
                    note=f"{early_f['id_student'].nunique():,} distinct students",
                ),
                dict(
                    label="Withdrawal rate",
                    value=percent(ratio(withdrawn_cnt, registrations)),
                    icon="chart",
                    note=f"{withdrawn_cnt:,} withdrawn learners",
                ),
                dict(
                    label="Zero-click W1–4 withdrawal",
                    value=percent(zero_w_pct),
                    icon="clock",
                    delta=f"vs {percent(q4_w_pct)} in Q4" if q4_w_pct is not None else None,
                    note="Learners with 0 clicks in weeks 1–4",
                ),
                dict(
                    label="VLE total clicks",
                    value=short_number(total_clicks, 2),
                    icon="book",
                    note="10.65M raw interaction events",
                ),
            ]
        )

        tier_order = ["Zero clicks", "Low (Q1)", "Moderate (Q2)", "High (Q3)", "Very High (Q4)"]
        tier_rows = []
        for tier in tier_order:
            sub = early_f.loc[early_f["engagement_tier"] == tier]
            if not sub.empty:
                tier_rows.append(
                    dict(
                        engagement_tier=tier,
                        students=int(len(sub)),
                        withdrawn=int(sub["is_withdrawn"].sum()),
                        withdrawal_pct=round(100.0 * sub["is_withdrawn"].mean(), 2),
                        completion_pct=round(100.0 * sub["is_completed"].mean(), 2),
                        avg_clicks_w1_4=round(float(sub["clicks_w1_4"].mean()), 1),
                    )
                )
        tier_summary = pd.DataFrame(tier_rows)

        bucket_order = ["Early", "On time", "1-3d late", "4-7d late", ">7d late"]
        bucket_rows = []
        for bucket in bucket_order:
            sub = late_f.loc[late_f["timeliness_bucket"] == bucket]
            total_sub = int(sub["submissions"].sum()) if not sub.empty else 0
            if total_sub > 0:
                fail_sub = int(sub.loc[sub["final_result"] == "Fail", "submissions"].sum())
                scored = sub.dropna(subset=["avg_score"])
                scored_n = int(scored["submissions"].sum())
                w_score = (
                    float((scored["avg_score"] * scored["submissions"]).sum()) / scored_n
                    if scored_n > 0
                    else None
                )
                bucket_rows.append(
                    dict(
                        timeliness_bucket=bucket,
                        submissions=total_sub,
                        fail_share_pct=round(100.0 * fail_sub / total_sub, 2),
                        weighted_avg_score=round(w_score, 2) if w_score is not None else None,
                    )
                )
        bucket_summary = pd.DataFrame(bucket_rows)

        mod_agg = (
            modules_df.groupby("code_module", as_index=False)
            .agg(
                students=("students", "sum"),
                withdrawn=("withdrawn", "sum"),
                failed=("failed", "sum"),
                completed=("passed", "sum"),
                distinction=("distinction", "sum"),
                median_clicks_w1_4=("median_clicks_w1_4", "mean"),
                late_submission_pct=("late_submission_pct", "mean"),
            )
            .assign(
                withdrawal_pct=lambda d: (100.0 * d["withdrawn"] / d["students"]).round(2),
                fail_pct=lambda d: (100.0 * d["failed"] / d["students"]).round(2),
                completion_pct=lambda d: (
                    100.0 * (d["completed"] + d["distinction"]) / d["students"]
                ).round(2),
            )
            .sort_values("withdrawal_pct", ascending=False)
        )

        left, right = st.columns([1, 1], gap="medium")
        with left, card():
            card_title(
                "Q1 · Early weeks 1–4 engagement vs outcomes",
                "Zero early engagement predicts nearly 80% withdrawal",
            )
            if tier_summary.empty:
                empty()
            else:
                plot(oulad_engagement_chart(tier_summary), "oulad_engagement")
        with right, card():
            card_title(
                "Q2 · Assessment timeliness vs fail share & score",
                "Risk spikes sharply beyond 7 days late",
            )
            if bucket_summary.empty:
                empty()
            else:
                plot(oulad_lateness_chart(bucket_summary), "oulad_lateness")

        left, right = st.columns([1, 1.3], gap="medium")
        with left, card():
            card_title(
                "Q3 · Withdrawal rate by course module",
                "CCC leads withdrawals (44.5%) and late submissions (66.3%)",
            )
            if mod_agg.empty:
                empty()
            else:
                plot(oulad_module_chart(mod_agg), "oulad_modules")
        with right, card():
            card_title(
                "Q4 · Early intervention timing curve (Weeks 1–12)",
                "Weeks 2–3 preserve >54% reachable dropouts with 1.56x–1.62x risk lift",
            )
            if weekly_f.empty:
                empty()
            else:
                plot(oulad_weekly_signal_chart(weekly_f), "oulad_weekly")

        with st.expander("Module presentations & weekly intervention metrics"):
            table(
                modules_f[
                    [
                        "code_module",
                        "code_presentation",
                        "students",
                        "withdrawal_pct",
                        "fail_pct",
                        "completion_pct",
                        "median_clicks_w1_4",
                        "late_submission_pct",
                    ]
                ].sort_values("withdrawal_pct", ascending=False),
                "oulad_module_presentations",
                {
                    "code_module": "Module",
                    "code_presentation": "Presentation",
                    "students": "Students",
                    "withdrawal_pct": "Withdrawn (%)",
                    "fail_pct": "Failed (%)",
                    "completion_pct": "Completed (%)",
                    "median_clicks_w1_4": "Median W1–4 clicks",
                    "late_submission_pct": "Late submissions (%)",
                },
            )
            table(
                weekly_f.sort_values("cutoff_week"),
                "oulad_weekly_signal",
                {
                    "cutoff_week": "Week",
                    "active_students": "Still enrolled",
                    "low_engagement_withdrawal_pct": "Low-eng withdrawn (%)",
                    "rest_withdrawal_pct": "Rest withdrawn (%)",
                    "risk_ratio": "Risk ratio",
                    "preventable_share_pct": "Reachable withdrawals (%)",
                },
            )
        st.caption(
            "Dataset: Open University Learning Analytics Dataset (OULAD), CC BY 4.0 · "
            "Kuzilek, Hlosta & Zdrahal (2017), DOI 10.6084/m9.figshare.5081998.v1."
        )

else:
    errors = data["quarantine"]
    total_errors = int(errors["Total"].sum()) if not errors.empty else 0
    open_errors = int(errors["Open"].sum()) if not errors.empty else 0
    metrics(
        [
            dict(
                label="Quality checks",
                value=str(manifest["quality_checks"]),
                icon="check",
                note="Published Gold snapshot",
            ),
            dict(
                label="Open issues",
                value=str(open_errors),
                icon="book",
                note="Quarantined records",
            ),
            dict(
                label="Resolved issues",
                value=str(total_errors - open_errors),
                icon="check",
                note="Replaced by valid source data",
            ),
            dict(
                label="Latest published load",
                value=f"{manifest['seconds']:.2f}" + " s",
                icon="clock",
                note="No-change incremental" if manifest.get("gold_reused") else manifest["mode"],
            ),
        ]
    )
    quality_tab, ops_tab = st.tabs(["Data quality", "Run history"])
    with quality_tab, card():
        card_title("Snapshot status", tag="Validated")
        st.markdown(
            '<div class="quality-summary"><b>'
            + (
                "No open data issues"
                if not open_errors
                else str(open_errors) + " records require attention"
            )
            + "</b><p>Data types, references, learner history, amounts, and aggregate totals are checked before publication.</p></div>",
            unsafe_allow_html=True,
        )
        st.caption(
            "Last validated "
            + pd.to_datetime(manifest["quality_checked_at"], utc=True).strftime(
                "%d %b %Y %H:%M UTC"
            )
            + ". No-change runs retain the quality results of the previous Gold snapshot."
        )
        if not errors.empty:
            table(errors, "quarantine_summary")
            with st.expander("Recently detected issues"):
                table(data["recent_errors"], "recent_issues")
    with ops_tab, card():
        card_title("Pipeline runs", "10 most recent runs")
        table(data["runs"], "pipeline_runs")
        with st.expander("Publication details"):
            st.json(
                {
                    key: manifest.get(key)
                    for key in [
                        "run_id",
                        "mode",
                        "started_at",
                        "finished_at",
                        "seconds",
                        "peak_rss_mib",
                        "fact_actions",
                        "extracted",
                        "rejected",
                    ]
                }
            )
        st.caption(
            "Incremental loading processes changes across the entire source, independently of analytical filters."
        )
        if backend == "parquet" or os.getenv("DW_DASHBOARD_ALLOW_PIPELINE", "0") != "1":
            st.caption(
                "Read-only dashboard. Run pipeline commands from the CLI, or explicitly enable "
                "the local operator control with DW_DASHBOARD_ALLOW_PIPELINE=1 (ClickHouse backend only)."
            )
        elif st.button("Run incremental load", type="primary"):
            try:
                with st.spinner("Loading, validating, and publishing…"):
                    result = subprocess.run(
                        [sys.executable, "cli.py", "pipeline", "--mode", "incremental"],
                        cwd=ROOT,
                        capture_output=True,
                        text=True,
                        timeout=1200,
                    )
                if result.returncode:
                    st.error(
                        "The pipeline did not complete. Review the run history and service logs before retrying."
                    )
                else:
                    st.cache_data.clear()
                    st.rerun()
            except subprocess.TimeoutExpired:
                st.error(
                    "The pipeline exceeded the waiting time. Check its recorded status before starting another run."
                )

with st.expander("Data sources and metric definitions"):
    st.caption(
        f"Source: {source_label}. Synthetic data for learning and demonstration, plus real CC BY 4.0 OULAD insights. Analytical queries share the same published snapshot and filters."
    )
    st.markdown(
        "**Net revenue** = original amount − discounts − refunds, attributed to the original payment date. **Completion rate** = completed / enrolled in the selected enrollment cohort. **Passing score** = at least 70% of questions."
    )
    st.caption(
        "The latest year ends on the last source enrollment date. Choose All time or Custom dates to include learning events after that date."
    )
    if prior:
        st.caption(
            f"Comparison period: {prior['start']:%d %b %Y} — {prior['end']:%d %b %Y}. Rate changes use percentage points. Leap years can have different day counts."
        )
    else:
        st.caption(
            "Comparisons are unavailable when the selected range has no matching prior period in the 2022–2024 calendar."
        )
    source = dict(
        run_id=manifest["run_id"],
        backend=backend,
        published_at=manifest["finished_at"],
        start=str(start),
        end=str(end),
        categories=selected_categories,
        comparison=prior,
        synthetic=page != "OULAD Insights",
        timezone="UTC",
        currency="VND",
    )
    st.download_button(
        "Download source metadata",
        json.dumps(source, ensure_ascii=False, indent=2, default=str).encode("utf-8"),
        file_name="source_metadata.json",
        mime="application/json",
    )
st.markdown(
    '<div class="footer"><span>Learning Warehouse · '
    + escape(source_label)
    + "</span><span>Snapshot "
    + escape(manifest["run_id"][:8])
    + " · VND / UTC</span></div>",
    unsafe_allow_html=True,
)
