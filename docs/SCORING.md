# Code Quality Scoring Rules

This document describes the exact scoring rules used by `app/scoring.py`.

---

## 1. The 5 Scored Metrics

Only these five metrics affect `score_percent` (0.0–100.0, starting from 100.0 and subtracting penalties):

1. **File Length (`file_length`)**
   - `loc > 500`: penalty `min(25.0, (loc - 500) / 40.0)`
   - `loc > 200` and `loc_vs_repo_median > 4.0`: penalty `8.0`
   - Short files are never penalised.

2. **Comment Ratio (`comment_ratio`)**
   - `sloc < 30`: no penalty (exempt).
   - `comment_ratio < 0.02`: penalty `20.0`.
   - `comment_ratio < 0.05`: penalty `12.0`.
   - High comment ratios are never penalised.

3. **Duplicate Ratio (`duplicate_ratio`)**
   - `duplicate_ratio > 0.25`: penalty `min(25.0, round(dup * 60, 1))`
   - `duplicate_ratio > 0.10`: penalty `min(15.0, round(dup * 50, 1))`

4. **Style Violations (`style_violations`)**
   - Continuous and monotonically non-decreasing:
     - `style_per_100 <= 5.0`: penalty `0.0`
     - `style_per_100 > 5.0`: penalty `min(25.0, round(style_per_100, 1))`

5. **Docstring Coverage (`docstring_coverage`)**
   - `docstring_coverage < 0.50`: penalty `round(10.0 * (1.0 - docstring_coverage), 1)`
   - High docstring coverage is never penalised.

---

## 2. Grade Cut-offs (Chosen by Us)

- **A**: `85.0 – 100.0`
- **B**: `70.0 – 84.9`
- **C**: `50.0 – 69.9`
- **D**: `0.0 – 49.9`
- There is **no F grade**. Unparseable files are returned as `unscored`.

---

## 3. Informational Structure Warnings (Do NOT Affect Score)

`structure_warnings` are surfaced to reviewers in `score_features()` and the API/UI, and **never** change `score_percent`:
- `max_complexity > 15`: High cyclomatic complexity
- `max_func_len > 80`: Long function
- `max_nesting > 4`: Deep nesting
