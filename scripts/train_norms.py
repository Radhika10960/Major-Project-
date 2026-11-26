"""Train the norms model for file length and comment ratio.

DESIGN DECISIONS (documented here, not learned from data):
- Reference set: repos with >= 1000 stars (bands ">5000" and "1000-5000").
  These are well-maintained projects that define "normal" Python code.
- Split: 80% reference repos for training, 20% held out for evaluation.
  Low-star repos (< 1000 stars) are always held out as a weak-proxy test set.
- Norms model: Quantile gradient boosting (p10, p50, p90) for file_length (loc)
  and comment_ratio, conditioned on context features only (project type, repo
  size, file role, folder depth).
- The other three scored metrics (duplicate_ratio, style_per_100,
  docstring_coverage) use SIMPLE DOCUMENTED THRESHOLDS — these are chosen by
  us, not learned from data. See docs/RESULTS.md.
- Project types with fewer than 15 reference repos fall back to "general".
- model_used reports "rule_based+norms" once this model is loaded.

Outputs:
  models/norms.joblib
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor

FEATURES_CSV = Path("data/processed/features_all.csv")
MANIFEST_CSV = Path("data/processed/repos_manifest.csv")
SKIPPED_JSON = Path("data/processed/extraction_skipped.json")
OUT_PATH = Path("models/norms.joblib")
MIN_REPOS_FOR_TYPE = 15
RANDOM_STATE = 42
HELD_OUT_FRACTION = 0.20   # fraction of reference repos kept for evaluation

# Context feature columns used by the norms model
NORM_FEATURES = [
    "project_type_enc",
    "n_repo_files",
    "is_test_file",
    "is_init_file",
    "is_script",
    "folder_depth",
    "repo_total_loc_log",
]

# Target metrics for quantile regression
TARGETS = ["loc", "comment_ratio"]
QUANTILES = {"p10": 0.10, "p50": 0.50, "p90": 0.90}


def main():
    random.seed(RANDOM_STATE)
    np.random.seed(RANDOM_STATE)

    # ------------------------------------------------------------------
    # 1. Load data
    # ------------------------------------------------------------------
    df = pd.read_csv(FEATURES_CSV)
    manifest = pd.read_csv(MANIFEST_CSV)

    # Normalise repo name  (manifest uses owner/repo; features uses owner__repo)
    manifest["repo_key"] = manifest["full_name"].str.replace("/", "__")

    # Attach star_band and stars
    band_map = dict(zip(manifest["repo_key"], manifest["star_band"]))
    stars_map = dict(zip(manifest["repo_key"], manifest["stars"]))
    df["star_band"] = df["repo"].map(band_map)
    df["stars"] = df["repo"].map(stars_map)

    # Reference set: 1000+ stars
    ref_repos = sorted(df[df["stars"] >= 1000]["repo"].unique())
    low_repos = sorted(df[df["stars"] < 1000]["repo"].unique())

    print(f"Reference repos (>= 1000 stars): {len(ref_repos)}")
    print(f"Low-star repos  (<  1000 stars): {len(low_repos)}")

    # ------------------------------------------------------------------
    # 2. Load project types from extraction_skipped.json
    # ------------------------------------------------------------------
    with open(SKIPPED_JSON, encoding="utf-8") as fh:
        skipped = json.load(fh)
    repo_types: dict[str, str] = {
        r: info["project_type"]
        for r, info in skipped.get("repo_project_types", {}).items()
    }
    df["project_type"] = df["repo"].map(repo_types).fillna("general")

    # ------------------------------------------------------------------
    # 3. Hold out 20% of reference repos for evaluation
    # ------------------------------------------------------------------
    random.shuffle(ref_repos)
    n_held = max(1, int(len(ref_repos) * HELD_OUT_FRACTION))
    held_out_ref = set(ref_repos[:n_held])
    train_ref = set(ref_repos[n_held:])

    df_train = df[df["repo"].isin(train_ref)].copy()
    df_held_ref = df[df["repo"].isin(held_out_ref)].copy()
    df_held_low = df[df["repo"].isin(low_repos)].copy()

    print(f"\nTrain reference  repos: {df_train['repo'].nunique()}, files: {len(df_train)}")
    print(f"Held-out reference    : {df_held_ref['repo'].nunique()}, files: {len(df_held_ref)}")
    print(f"Held-out low-star     : {df_held_low['repo'].nunique()}, files: {len(df_held_low)}")

    # ------------------------------------------------------------------
    # 4. Encode project type
    # ------------------------------------------------------------------
    # Count types in TRAINING set only
    train_type_counts = df_train.groupby("project_type")["repo"].nunique().to_dict()
    print(f"\nProject type repo counts in training set:")
    for t, c in sorted(train_type_counts.items()):
        status = "QUALIFIES" if c >= MIN_REPOS_FOR_TYPE else "FALLS BACK to general"
        print(f"  {t:<12}: {c:>3} repos  -> {status}")

    # Types that qualify
    qualifying_types = {t for t, c in train_type_counts.items() if c >= MIN_REPOS_FOR_TYPE}
    print(f"\nQualifying types: {sorted(qualifying_types)}")

    # Encode: qualifying types get unique ints; everything else maps to "general" code
    type_enc: dict[str, int] = {}
    code = 1
    for t in sorted(qualifying_types):
        type_enc[t] = code
        code += 1
    type_enc["general"] = 0  # fallback

    def encode_type(series: pd.Series) -> pd.Series:
        return series.apply(lambda t: type_enc.get(t if t in qualifying_types else "general", 0))

    df_train["project_type_enc"] = encode_type(df_train["project_type"])
    df_held_ref["project_type_enc"] = encode_type(df_held_ref["project_type"])
    df_held_low["project_type_enc"] = encode_type(df_held_low["project_type"])

    # ------------------------------------------------------------------
    # 5. Train quantile GBM for each target × quantile
    # ------------------------------------------------------------------
    trained_models: dict[str, dict[str, GradientBoostingRegressor]] = {}

    for target in TARGETS:
        y_col = target
        if y_col not in df_train.columns:
            print(f"WARNING: '{y_col}' not in features CSV; skipping.")
            continue

        # Clip outliers for training stability
        if target == "loc":
            clip_max = df_train[y_col].quantile(0.99)
            y_train = df_train[y_col].clip(upper=clip_max)
        else:
            y_train = df_train[y_col].clip(0, 1)

        X_train = df_train[NORM_FEATURES].fillna(0.0).values

        trained_models[target] = {}
        for q_name, alpha in QUANTILES.items():
            model = GradientBoostingRegressor(
                loss="quantile",
                alpha=alpha,
                n_estimators=200,
                max_depth=4,
                learning_rate=0.05,
                random_state=RANDOM_STATE,
            )
            model.fit(X_train, y_train)
            trained_models[target][q_name] = model
            print(f"  Trained {target} {q_name} (alpha={alpha})")

    # ------------------------------------------------------------------
    # 6. Baseline: percentile table per qualifying project type
    # ------------------------------------------------------------------
    baseline_table: dict[str, dict[str, dict]] = {}
    for target in TARGETS:
        baseline_table[target] = {}
        for ptype in list(qualifying_types) + ["general"]:
            subset = df_train[df_train["project_type"] == ptype][target].dropna()
            if len(subset) < 10:
                subset = df_train[target].dropna()  # fallback to global
            baseline_table[target][ptype] = {
                "p10": round(float(np.percentile(subset, 10)), 4),
                "p50": round(float(np.percentile(subset, 50)), 4),
                "p90": round(float(np.percentile(subset, 90)), 4),
                "n": int(len(subset)),
            }

    print(f"\n--- Percentile table (training set) ---")
    for target in TARGETS:
        print(f"\n{target}:")
        for ptype, row in sorted(baseline_table[target].items()):
            print(f"  {ptype:<12}: p10={row['p10']:.3f}  p50={row['p50']:.3f}  p90={row['p90']:.3f}  n={row['n']}")

    # ------------------------------------------------------------------
    # 7. Save
    # ------------------------------------------------------------------
    Path("models").mkdir(exist_ok=True)
    bundle = {
        "models": trained_models,
        "norm_features": NORM_FEATURES,
        "type_enc": type_enc,
        "qualifying_types": list(qualifying_types),
        "baseline_table": baseline_table,
        "targets": TARGETS,
        "quantiles": list(QUANTILES.keys()),
        "train_repo_count": int(df_train["repo"].nunique()),
        "held_ref_repo_count": int(df_held_ref["repo"].nunique()),
        "held_low_repo_count": int(df_held_low["repo"].nunique()),
        "held_out_ref_repos": list(held_out_ref),
        "low_star_repos": list(low_repos),
        "min_repos_for_type": MIN_REPOS_FOR_TYPE,
    }
    joblib.dump(bundle, OUT_PATH)
    print(f"\nSaved: {OUT_PATH}")
    print("model_used will report: rule_based+norms")


if __name__ == "__main__":
    main()
