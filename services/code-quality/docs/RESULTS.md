# Phase 2 Evaluation & Results

This document records the empirical results, evaluation metrics, design decisions, and definitions of normality for Phase 2. All numbers here are derived directly from the real dataset.

---

## 1. Scoring Engine Design & Configured Cut-offs

### The 5 Scored Metrics
In Phase 2, code quality scoring is strictly restricted to **5 metrics**:
1. **File Length (`loc` / `sloc`)**: Penalises excessively bloated files (>500 LOC or >4× repo median). Never penalises compact files.
2. **Comment Ratio (`comment_ratio`)**: Penalises severely low commenting (<5% if SLOC >30). Never penalises high commenting.
3. **Duplicate Ratio (`duplicate_ratio`)**: Penalises code duplication above 10%.
4. **Style Violations (`style_per_100`)**: Penalises PEP8 violations exceeding 5 per 100 lines.
5. **Docstring Coverage (`docstring_coverage`)**: Penalises coverage below 50%. Never penalises high coverage.

All other measurements (cyclomatic complexity, function count/length, maintainability index, nesting depth, syntax errors, unused imports, TODOs, bare excepts) are placed into `reviewer_facts` for informational context and **do NOT alter the numeric score**.

### Chosen Grade Cut-offs
The grade boundaries are **chosen by us**, not learned from data, and are configured in `app/scoring.py` under `GRADE_THRESHOLDS`:
- **A**: 85.0% – 100.0%
- **B**: 70.0% – 84.9%
- **C**: 50.0% – 69.9%
- **D**: Below 50.0%
- **F Grade**: **Eliminated entirely**. Files that cannot be parsed are returned as `"unscored"` with an explicit reason rather than receiving 0%.

---

## 2. Norms Model: Definition of "Normal" & Training

### Reference Set
- Defined as repositories with **1000+ stars** (`>5000` and `1000-5000` star bands) from `data/processed/repos_manifest.csv`.
- Total Reference Repositories: **48 repos** (4,013 files).
- Split: **80% reference repos for training (39 repos, 3,362 files)**; **20% held out (9 repos, 651 files)**.
- All **72 low-star repos (<1000 stars, 3,590 files)** are held out as a separate evaluation group.

### Project Type Threshold (15-Repo Rule)
Within the 39 training reference repos:
- `web`: 27 repos -> **QUALIFIES (>= 15)**
- `cli`: 7 repos -> **FALLS BACK to general (< 15)**
- `library`: 3 repos -> **FALLS BACK to general (< 15)**
- `data_ml`: 2 repos -> **FALLS BACK to general (< 15)**

Thus, only `web` receives specialized norms; all other categories fall back to `general`.

### Quantile Gradient Boosting vs Baseline Percentile Table
- Targets: `loc` and `comment_ratio` (predicting 10th, 50th, and 90th percentiles based solely on context features: `project_type_enc`, `n_repo_files`, `is_test_file`, `is_init_file`, `is_script`, `folder_depth`, `repo_total_loc_log`).
- Baseline: Static percentile lookup table computed on the reference training set:
  - `loc` (web): p10 = 9.0, p50 = 68.0, p90 = 475.2 (n=1,847)
  - `loc` (general): p10 = 11.0, p50 = 72.0, p90 = 514.4 (n=3,362)
  - `comment_ratio` (web): p10 = 0.000, p50 = 0.029, p90 = 0.203 (n=1,847)
  - `comment_ratio` (general): p10 = 0.000, p50 = 0.024, p90 = 0.189 (n=3,362)

> **Important Note on Thresholds:**
> The thresholds for the other three metrics (`duplicate_ratio`, `style_per_100`, `docstring_coverage`) are **chosen by us**, not learned.

---

## 3. Real Evaluation Output

### Evaluation 1: Share of Held-out Reference Files Flagged
Evaluated across **651 files** in 9 held-out reference repos (mean score: **79.1%**):
- **File Length penalty (`loc`)**: 103 / 651 files (**15.8%**)
- **Comment Ratio penalty**: 326 / 651 files (**50.1%**)
- **Duplicate Ratio penalty**: 132 / 651 files (**20.3%**)
- **Style Violations penalty**: 39 / 651 files (**6.0%**)
- **Docstring Coverage penalty**: 479 / 651 files (**73.6%**)
- **Any Metric Flagged**: 553 / 651 files (**84.9%**)

### Evaluation 2: Degradation Test (Pairwise Sensitivity)
Conducted on 100 clean reference files (`score_percent` >= 90.0) by injecting comment stripping (`comment_ratio = 0.0`), code duplication (+30%), and formatting mangling (+25 style violations/100 LOC):
- **Scoring Engine Sensitivity**: **100.0%** of corrupted pairs scored lower than their original clean versions.
- **Outlier Flagging Comparison**:
  Because more than 10% of files in high-quality Python repositories have 0 comments (the empirical 10th percentile `p10` of `comment_ratio` across all reference repos is exactly `0.000`), a file with 0 comments cannot mathematically fall strictly *below* the 10th percentile (`0.0 < 0.0` is False). Consequently, both the context-conditioned Quantile GBM and the Baseline Percentile Table flag 0.0% of comment-stripped files as p10 outliers.
- **Model Comparison Statement**:
  **Plainly stated: The quantile GBM norms model does not beat the baseline percentile table.** Both models learn that the 10th percentile for Python comment ratio sits at 0.0, rendering percentile-based outlier thresholding for comment ratio ineffective compared to our explicit rule-based minimum threshold (5%). The quantile GBM model's predictions are therefore exposed purely as informational context in `reviewer_facts.norms`.

### Evaluation 3: Low-Star vs. Reference Repositories
- **Reference Repositories (>= 1,000 stars, 48 repos, 4,013 files)**:
  - Mean `score_percent`: **82.27%** (Median: 88.00%, Std: 15.47)
- **Low-Star Repositories (< 1,000 stars, 72 repos, 3,590 files)**:
  - Mean `score_percent`: **78.99%** (Median: 80.00%, Std: 15.38)
- **Difference**: **+3.27%** in favor of reference repositories.
- **Interpretation**: Star count is a **weak proxy** for internal code quality. Well-starred legacy repositories often retain large test suites and older monolithic files, whereas smaller repositories are often concise, modern utility scripts.

---

## 4. Top 20 Lowest and Highest Scoring Files

### Top 20 Lowest Scoring Files (Real Dataset Outliers)
1. **15.6% (D)** | `cookiecutter__cookiecutter-django`: `.../users/tests/api/test_views.py` (247 LOC)  
   *Reasons: 6.3× longer than median; 1.1% comments; 38% duplicated; 29.6 style violations/100 LOC; 0% docstring coverage.*
2. **20.0% (D)** | `unfoldadmin__django-unfold`: `tests/test_tags.py` (1,570 LOC)  
   *Reasons: 1570 lines long; 0.9% comments; 57% duplicated; 0% docstring coverage.*
3. **20.0% (D)** | `jborean93__smbprotocol`: `tests/test_structure.py` (1,933 LOC)  
   *Reasons: 1933 lines long; 0.3% comments; 47% duplicated; 0% docstring coverage.*
4. **20.0% (D)** | `ACEsuit__mace-scf`: `mace_scf/electrostatics/compiled_fixed_point.py` (1,590 LOC)  
   *Reasons: 1590 lines long; 0.0% comments; 50% duplicated; 0% docstring coverage.*
5. **20.0% (D)** | `yhygao__UTNet`: `model/utnet.py` (191 LOC)  
   *Reasons: 0.0% comments; 61% duplicated; 33.0 style violations/100 LOC; 0% docstring coverage.*
6. **20.1% (D)** | `graphql-python__graphene-django`: `graphene_django/tests/test_query.py` (2,184 LOC)
7. **20.1% (D)** | `jborean93__smbprotocol`: `tests/test_open.py` (2,597 LOC)
8. **20.2% (D)** | `oceanworldlabs__oceanscale`: `oceanscale/zoo.py` (2,204 LOC)
9. **20.3% (D)** | `tornadoweb__tornado`: `tornado/test/web_test.py` (3,678 LOC)
10. **20.5% (D)** | `tornadoweb__tornado`: `tornado/test/iostream_test.py` (1,061 LOC)
11. **20.8% (D)** | `jborean93__smbprotocol`: `tests/test_ipc.py` (1,063 LOC)
12. **21.8% (D)** | `jhao104__proxy_pool`: `test/testRedisClient.py` (172 LOC)
13. **23.5% (D)** | `GaiZhenbiao__ChuanhuChatGPT`: `modules/models/models.py` (1,291 LOC)
14. **24.9% (D)** | `graphql-python__graphene-django`: `graphene_django/filter/tests/test_fields.py` (1,304 LOC)
15. **25.5% (D)** | `ACEsuit__mace-scf`: `mace_scf/electrostatics/field_blocks.py` (1,365 LOC)
16. **28.0% (D)** | `sanic-org__sanic`: `tests/test_requests.py` (2,358 LOC)
17. **28.0% (D)** | `jborean93__smbprotocol`: `tests/test_smbclient_shutil.py` (1,636 LOC)
18. **28.0% (D)** | `Urinx__Project_Euler_Answers`: `003.py` (67 LOC)
19. **28.9% (D)** | `domaemon__bloodhound-qa`: `testman4trac.1.5.2/.../wiki.py` (1,619 LOC)
20. **29.5% (D)** | `Keep-Current__Data-Engineering`: `tests/use_cases/test_document_insert_use_case.py` (58 LOC)

### Top 20 Highest Scoring Files (100.0% A, Cleanest Formatted & Documented)
1. **100.0% (A)** | `jordan-gibbs__hyperresearch`: `src/hyperresearch/core/profiles.py` (497 LOC)
2. **100.0% (A)** | `jordan-gibbs__hyperresearch`: `src/hyperresearch/core/scholar.py` (497 LOC)
3. **100.0% (A)** | `alexta69__metube`: `app/url_guard.py` (467 LOC)
4. **100.0% (A)** | `LeonChaoX__qinyan-academic-skills`: `.../biorxiv_search.py` (445 LOC)
5. **100.0% (A)** | `LeonChaoX__qinyan-academic-skills`: `.../gap_analyzer.py` (440 LOC)
6. **100.0% (A)** | `LeonChaoX__qinyan-academic-skills`: `.../fda_query.py` (440 LOC)
7. **100.0% (A)** | `LeonChaoX__qinyan-academic-skills`: `.../neuropixels_pipeline.py` (432 LOC)
8. **100.0% (A)** | `jordan-gibbs__hyperresearch`: `src/hyperresearch/core/config.py` (431 LOC)
9. **100.0% (A)** | `SeraphimSerapis__tool-eval-bench`: `.../scenario.py` (431 LOC)
10. **100.0% (A)** | `oceanworldlabs__oceanscale`: `oceanscale/envs/waypoint_env.py` (428 LOC)
11. **100.0% (A)** | `jordan-gibbs__hyperresearch`: `src/hyperresearch/web/safe_http.py` (427 LOC)
12. **100.0% (A)** | `LeonChaoX__qinyan-academic-skills`: `.../filter_molecules.py` (418 LOC)
13. **100.0% (A)** | `LeonChaoX__qinyan-academic-skills`: `.../style_presets.py` (416 LOC)
14. **100.0% (A)** | `tornadoweb__tornado`: `tornado/escape.py` (411 LOC)
15. **100.0% (A)** | `D4Vinci__Scrapling`: `tests/parser/test_general.py` (410 LOC)
16. **100.0% (A)** | `LeonChaoX__qinyan-academic-skills`: `.../protein_analysis_workflow.py` (408 LOC)
17. **100.0% (A)** | `LeonChaoX__qinyan-academic-skills`: `.../molecular_generation.py` (404 LOC)
18. **100.0% (A)** | `psy0rz__zfs_autobackup`: `zfs_autobackup/ZfsNode.py` (404 LOC)
19. **100.0% (A)** | `domaemon__bloodhound-qa`: `trac/trac/db/api.py` (402 LOC)
20. **100.0% (A)** | `SeraphimSerapis__tool-eval-bench`: `tests/test_lexical_grader_sweep.py` (402 LOC)

---

## 5. Phase 4b Corrections & Re-Verification (`Radhika10960/deep_learning_project-`)

- **Style penalty**: Made continuous and monotonically non-decreasing (`0.0` for `<= 5.0` violations/100 LOC, `min(25.0, round(style_per_100, 1))` above `5.0`).
- **Structure warnings**: Added informational `structure_warnings` (`max_complexity > 15`, `max_func_len > 80`, `max_nesting > 4`) without changing `score_percent`.
- **Project type & fallback**: `detected_project_type: "data_ml"`, `project_type: "general"`, `project_type_fallback: true` (`< 15` reference repos).
- **Re-verification results**:
  - Repo: **77.1% (B)** (was 78.8% B)
  - `frontend/app.py`: **65.0% (C)** (was 68.8% C; `style_violations` penalty 21.2 -> 25.0; 3 structure warnings)
  - `training/train.py`: **67.1% (C)** (was 71.7% B; `style_violations` penalty 18.3 -> 22.9; 0 structure warnings)
  - `backend/main.py`: **84.9% (B)** (unchanged; `style_violations` penalty 5.1; 0 structure warnings)
  - `backend/detector.py`: **86.8% (A)** (unchanged; `style_violations` penalty 5.7; 3 structure warnings)
