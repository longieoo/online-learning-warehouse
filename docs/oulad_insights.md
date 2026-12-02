# Business Insights & Recommendations (OULAD Real-World Dataset)

To complement the synthetic transactional warehouse (which validates incremental CDC triggers, quarantine, and crash recovery), the repository integrates the anonymized **Open University Learning Analytics Dataset (OULAD)** across **32,593 module registrations** (**28,785** distinct students), **22 module-presentations**, **173,912 assessment submissions**, and **10,655,280 VLE interaction events** (**39,605,099** total clicks).

All figures below were computed by `python cli.py oulad` from `gold_oulad.*` after passing all **25 fail-closed OULAD quality checks** ([oulad-quality.json](verification/oulad-quality.json), [oulad-manifest.json](verification/oulad-manifest.json)), including exact **39,605,099-click conservation** from raw CSV to PostgreSQL Silver to ClickHouse Gold.

## Executive Summary

| Metric | Observed Value |
|---|---|
| Total module registrations / distinct students | **32,593** / **28,785** |
| Course outcomes | **47.20%** completed (Pass/Distinction) · **31.16%** withdrawn · **21.64%** failed |
| Weeks 1–4 Zero-click withdrawal vs Very High (Q4) | **79.88%** vs **13.56%** (**5.89x** higher withdrawal; **4.93%** vs **72.83%** completion) |
| Learners with ≥1 late submission vs zero late | **23.89%** vs **20.03%** fail rate (avg score **71.17** vs **75.11**) |
| Severe lateness cliff (`>7 days late` vs `Early`) | **29.84%** vs **11.58%** fail-cohort share; weighted score drops **78.25 → 62.46** |
| Highest-withdrawal module | **CCC** (**44.54%** withdrawn, **66.30%** late submissions) |
| Optimal primary intervention window | **Weeks 2–3** (**1.56x–1.62x** relative risk; **54.0%–56.1%** of all withdrawals still reachable) |

---

## 1. How Early VLE Engagement (Weeks 1–4) Predicts Withdrawal

Learners are segmented within each module-presentation by cumulative Virtual Learning Environment (VLE) clicks during the first four weeks (`study_week` 1–4, days 0–27):

| Weeks 1–4 Tier | Registrations | Avg W1–4 Clicks | Withdrawn | Withdrawal Rate | Fail Rate | Completion Rate |
|---|---:|---:|---:|---:|---:|---:|
| Zero clicks | 4,707 | 0.0 | 3,760 | **79.88%** | 15.19% | 4.93% |
| Low (Q1) | 7,045 | 52.6 | 2,512 | **35.66%** | 32.85% | 31.50% |
| Moderate (Q2) | 6,954 | 157.1 | 1,663 | **23.91%** | 25.80% | 50.29% |
| High (Q3) | 6,935 | 281.0 | 1,278 | **18.43%** | 18.50% | 63.07% |
| Very High (Q4) | 6,952 | 628.5 | 943 | **13.56%** | 13.61% | 72.83% |

**Key takeaway:** Engagement in the first 28 days monotonically separates thriving cohorts from dropouts. Crossing even from `Zero clicks` to `Low (Q1)` cuts withdrawal by **44.22 percentage points** (`79.88% -> 35.66%`), and reaching `Moderate (Q2)` pushes completion above **50%**.

---

## 2. How Late Assessment Submissions Relate to Failure

Across **25,843** students who submitted at least one graded assessment:

- **No late submissions (`10,495` students):** **20.03%** fail rate, **61.75%** completion, mean score **75.11**.
- **At least 1 late submission (`15,348` students):** **23.89%** fail rate (`+3.86 pp`), **57.99%** completion (`-3.76 pp`), mean score **71.17** (`-3.94` points).

Breaking down the **169,138** non-banked submissions with explicit due dates reveals a distinct **7-day risk cliff**:

| Submission Timeliness | Submissions | Weighted Avg Score | Fail-Cohort Share | Withdrawn-Cohort Share |
|---|---:|---:|---:|---:|
| Early (`< due date`) | 90,351 | **78.25** | 11.58% | 5.17% |
| On time (`= due date`) | 29,469 | 70.51 | 21.00% | 8.86% |
| 1–3 days late | 30,512 | 77.06 | 20.05% | 10.74% |
| 4–7 days late | 12,904 | 75.79 | 20.98% | 9.15% |
| **> 7 days late** | **5,902** | **62.46** | **29.84%** | **15.62%** |

**Key takeaway:** Short delays (`1–7 days`, likely reflecting approved short tutor extensions in OU courses) show nearly flat fail shares (`20%–21%`), whereas submissions exceeding **7 days late** exhibit a sharp drop in score (`-15.79` points vs Early) and nearly triple the failure and withdrawal shares.

---

## 3. Modules with the Highest Withdrawal & Failure Risk

| Module | Presentations | Registrations | Withdrawal Rate | Fail Rate | Completion Rate | Median W1–4 Clicks | Late Submission % |
|---|---:|---:|---:|---:|---:|---:|---:|
| **CCC** | 2 | 4,434 | **44.54%** | 17.61% | 37.84% | 161.5 | **66.30%** |
| **DDD** | 4 | 6,272 | **35.87%** | 22.51% | 41.61% | 141.0 | 24.66% |
| **FFF** | 4 | 7,762 | 30.96% | 22.04% | 47.00% | 326.2 | 10.54% |
| **BBB** | 4 | 7,909 | 30.19% | 22.34% | 47.46% | 69.8 | 44.84% |
| **EEE** | 3 | 2,934 | 24.61% | 19.15% | 56.24% | 244.7 | 14.90% |
| **AAA** | 2 | 748 | 16.84% | 12.17% | **70.99%** | 261.5 | 26.37% |
| **GGG** | 3 | 2,534 | 11.52% | **28.73%** | 59.75% | 32.0 | 10.15% |

**Key takeaway:**
- **CCC** combines extreme withdrawal (**44.54%**) with the highest late-submission rate (**66.30%**), signaling pacing overload or deadline misalignment.
- **GGG** shows the opposite failure mode: low early withdrawal (**11.52%**) paired with the highest final **Fail rate (28.73%)** and very low VLE activity (**32.0** median W1–4 clicks) — learners stay enrolled without mastering assessments.

---

## 4. Optimal Early Intervention Timing

Evaluating cumulative VLE clicks through each `cutoff_week` (`1..12`) among learners still enrolled at week end (`date_unregistration IS NULL OR date_unregistration >= cutoff_week * 7`):

| Cutoff Week | Still Enrolled | Low-Engagement Withdrawal % | Rest Withdrawal % | Relative Risk | Withdrawals Still Reachable |
|---:|---:|---:|---:|---:|---:|
| **Week 1** | 29,196 | 31.78% | 19.98% | 1.59x | 66.63% (6,767 / 10,156) |
| **Week 2** | 28,128 | 27.69% | 17.73% | 1.56x | **56.11%** (5,699 / 10,156) |
| **Week 3** | 27,913 | 27.49% | 16.99% | **1.62x** | **54.00%** (5,484 / 10,156) |
| **Week 4** | 27,553 | 25.75% | 16.18% | 1.59x | 50.45% (5,124 / 10,156) |
| **Week 6** | 27,034 | 23.80% | 14.75% | 1.61x | 45.34% (4,605 / 10,156) |
| **Week 8** | 26,532 | 22.15% | 13.22% | 1.68x | 40.40% (4,103 / 10,156) |
| **Week 12** | 25,733 | 18.16% | 11.05% | 1.64x | 32.53% (3,304 / 10,156) |

*(Note: **33.37%** of eventual withdrawals unenroll before the end of Week 1, including pre-course deregistrations prior to day 0.)*

---

## Recommendations

1. **Two-stage early warning cadence (Week 1 onboarding + Week 2–3 advisor outreach):**
   - Trigger an automated login/onboarding nudge at the end of **Week 1** for registered learners with **0 cumulative clicks** (`79.88%` historical withdrawal risk).
   - Launch primary human/tutor outreach in **Weeks 2–3** for bottom-quartile VLE learners: risk separation reaches **1.62x** by Week 3 while **54%–56%** of all withdrawals remain enrolled and reachable (waiting until Week 8 forfeits an additional ~1,380 dropouts).
2. **Escalate `>7-day` late submissions for formative check-ins:**
   - Treat **1–7 day** delays as normal operational slack, but route any learner crossing **`>7 days late`** (especially in **CCC** and **BBB**) directly to study-planning support before subsequent TMAs compound score loss.
3. **Prioritize course redesign on CCC and GGG with tailored interventions:**
   - **CCC** needs workload/assessment pacing relief in Weeks 1–6 to curb both late submissions (`66.3%`) and withdrawals (`44.5%`).
   - **GGG** needs formative mastery checkpoints rather than anti-dropout nudges, since students remain registered but fail at `28.7%`.

---

## Attribution & Methodological Limits

- **Dataset:** Open University Learning Analytics Dataset (OULAD), **CC BY 4.0** — Kuzilek, J., Hlosta, M., & Zdrahal, Z. (2017). *Open University Learning Analytics Dataset*. Scientific Data, 4, 170171. DOI: [`10.6084/m9.figshare.5081998.v1`](https://doi.org/10.6084/m9.figshare.5081998.v1).
- **Limits:** Relationships reported here are observational, not causal experiments. In OULAD, early unregistrations suppress subsequent VLE activity; `mart_oulad_weekly_signal` mitigates look-ahead bias at each cutoff week `w` by filtering out learners who already unregistered prior to `day w * 7`. Results reflect UK Open University cohorts (`2013B–2014J`) and may differ for self-paced consumer MOOCs.
