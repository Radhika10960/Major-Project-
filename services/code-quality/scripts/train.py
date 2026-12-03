"""Train the quality model. Run:  python -m scripts.train
Needs data/processed/features.csv and data/labels/label_sheet.csv (filled in).
"""
from pathlib import Path
import joblib, numpy as np, pandas as pd
from scipy.stats import spearmanr
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.features import FEATURE_NAMES
from app.scoring import rule_based_score


def main(features_csv="data/processed/features.csv", labels_csv="data/labels/label_sheet.csv"):
    feats = pd.read_csv(features_csv)
    lab = pd.read_csv(labels_csv)
    for c in ("label_a", "label_b"):
        lab[c] = pd.to_numeric(lab[c], errors="coerce")
    both = lab.dropna(subset=["label_a", "label_b"])
    if len(both) > 10:
        print(f"Rater agreement (Spearman, n={len(both)}):", round(spearmanr(both.label_a, both.label_b)[0], 3))
    lab["label"] = lab[["label_a", "label_b"]].mean(axis=1)
    df = feats.merge(lab[["repo", "path", "label"]].dropna(), on=["repo", "path"])
    print("labelled files:", len(df), "| repos:", df.repo.nunique())
    if len(df) < 100 or df.repo.nunique() < 10:
        print("WARNING: very small dataset, results will be unreliable.")

    X, y, groups = df[FEATURE_NAMES].values, df.label.values, df.repo.values
    baseline = np.array([1 + 4 * rule_based_score(r)[0] / 100 for r in df[FEATURE_NAMES].to_dict("records")])
    print(f"\n{'model':<18}{'MAE':>8}{'Spearman':>10}")
    print(f"{'rule_baseline':<18}{mean_absolute_error(y, baseline):>8.3f}{spearmanr(y, baseline)[0]:>10.3f}")

    candidates = {
        "ridge": make_pipeline(StandardScaler(), Ridge(alpha=1.0)),
        "random_forest": RandomForestRegressor(n_estimators=300, min_samples_leaf=3, random_state=0, n_jobs=-1),
        "gradient_boost": GradientBoostingRegressor(random_state=0),
    }
    cv = GroupKFold(n_splits=min(5, df.repo.nunique()))   # split by REPO, never by file
    best_name, best_mae = None, 1e9
    for name, model in candidates.items():
        oof = np.zeros(len(df))
        for tr, te in cv.split(X, y, groups):
            model.fit(X[tr], y[tr]); oof[te] = model.predict(X[te])
        mae = mean_absolute_error(y, oof)
        print(f"{name:<18}{mae:>8.3f}{spearmanr(y, oof)[0]:>10.3f}")
        if mae < best_mae:
            best_name, best_mae = name, mae

    model = candidates[best_name].fit(X, y)
    if hasattr(model, "feature_importances_"):
        imp = sorted(zip(FEATURE_NAMES, model.feature_importances_), key=lambda t: -t[1])[:8]
        print("\nTop features:", ", ".join(f"{k}={v:.2f}" for k, v in imp))
    Path("models").mkdir(exist_ok=True)
    joblib.dump({"name": best_name, "model": model, "features": FEATURE_NAMES}, "models/quality_model.joblib")
    print(f"\nSaved models/quality_model.joblib ({best_name}, CV MAE {best_mae:.3f})")


if __name__ == "__main__":
    main()
