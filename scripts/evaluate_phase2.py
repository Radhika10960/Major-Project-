"""Evaluation script for Phase 2D.
Computes real outputs for:
1. Share of held-out reference files flagged per metric.
2. Degradation test: strip comments, duplicate blocks, mangle formatting in clean held-out files.
   Report % of pairs scored lower for norms model and percentile baseline.
3. Mean score_percent of low-star vs reference repos (weak proxy).
4. Top 20 lowest and top 20 highest scoring files.
"""
from __future__ import annotations
import json
import random
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from app.features import extract_file_features, add_repo_context
from app.scoring import score_features, QualityScorer

FEATURES_CSV = Path("data/processed/features_all.csv")
MANIFEST_CSV = Path("data/processed/repos_manifest.csv")
NORMS_PATH = Path("models/norms.joblib")
SKIPPED_JSON = Path("data/processed/extraction_skipped.json")

def main():
    norms_bundle = joblib.load(NORMS_PATH)
    held_out_ref_repos = set(norms_bundle["held_out_ref_repos"])
    low_star_repos = set(norms_bundle["low_star_repos"])
    
    df = pd.read_csv(FEATURES_CSV)
    with open(SKIPPED_JSON, encoding="utf-8") as fh:
        skipped = json.load(fh)
    repo_types = {r: info["project_type"] for r, info in skipped.get("repo_project_types", {}).items()}
    df["project_type"] = df["repo"].map(repo_types).fillna("general")

    manifest = pd.read_csv(MANIFEST_CSV)
    manifest["repo_key"] = manifest["full_name"].str.replace("/", "__")
    stars_map = dict(zip(manifest["repo_key"], manifest["stars"]))
    df["stars"] = df["repo"].map(stars_map)

    # 1. Share of held-out reference files flagged per metric
    df_held = df[df["repo"].isin(held_out_ref_repos)].copy()
    print("="*60)
    print(f"1. HELD-OUT REFERENCE FILES EVALUATION (n={len(df_held)} files in {df_held['repo'].nunique()} repos)")
    print("="*60)
    
    # Let's score all held-out reference files
    flagged_counts = {
        "file_length": 0,
        "comment_ratio": 0,
        "duplicate_ratio": 0,
        "style_violations": 0,
        "docstring_coverage": 0,
        "any_flag": 0,
    }
    
    scores = []
    for _, row in df_held.iterrows():
        f = row.to_dict()
        res = score_features(f)
        sub = res["sub_scores"]
        scores.append(res["score_percent"])
        any_f = False
        for m in ["file_length", "comment_ratio", "duplicate_ratio", "style_violations", "docstring_coverage"]:
            if sub[m]["penalty"] > 0:
                flagged_counts[m] += 1
                any_f = True
        if any_f:
            flagged_counts["any_flag"] += 1

    total_h = len(df_held)
    print(f"Share of held-out reference files flagged per metric:")
    for m, cnt in flagged_counts.items():
        pct = (cnt / total_h) * 100
        print(f"  - {m:<20}: {cnt:>4}/{total_h} ({pct:.1f}%)")
    print(f"Held-out reference mean score_percent: {np.mean(scores):.1f}%")

    # 2. Degradation Test on clean held-out reference files
    print("\n" + "="*60)
    print("2. DEGRADATION TEST ON HELD-OUT REFERENCE FILES")
    print("="*60)
    
    # Pick clean files: score >= 90
    clean_files = []
    for _, row in df_held.iterrows():
        f = row.to_dict()
        res = score_features(f)
        if res["score_percent"] >= 90.0:
            clean_files.append(f)
            
    print(f"Found {len(clean_files)} clean reference files (score_percent >= 90) out of {total_h}")
    # Sample up to 100 for degradation test
    random.seed(42)
    sample_clean = clean_files if len(clean_files) <= 100 else random.sample(clean_files, 100)

    # We test degradation under 3 types of corruption:
    # A) Stripped comments (comment_ratio -> 0.0)
    # B) Duplicated blocks (duplicate_ratio -> 0.35)
    # C) Mangled formatting (style_per_100 -> 35.0)
    # D) Combined degradation
    
    # We compare:
    # 1) Rule-based scoring with 5 metrics
    # 2) Norms-based flag vs Baseline-table flag
    
    # Norms model evaluation:
    # For file length and comment ratio, does norms model flag outliers properly compared to baseline table?
    # Specifically, when comments are stripped, does norms model detect comment_ratio below p10?
    norm_models = norms_bundle["models"]
    type_enc = norms_bundle["type_enc"]
    norm_feats = norms_bundle["norm_features"]
    baseline_table = norms_bundle["baseline_table"]
    
    # Test degradation on rule score:
    scored_lower_count = 0
    norms_detected_drop = 0
    baseline_detected_drop = 0
    
    for f in sample_clean:
        orig_res = score_features(f)
        orig_score = orig_res["score_percent"]
        
        # Degrade: strip comments and duplicate
        degraded = dict(f)
        degraded["comment_ratio"] = 0.00
        degraded["duplicate_ratio"] = min(1.0, f.get("duplicate_ratio", 0) + 0.30)
        degraded["style_per_100"] = f.get("style_per_100", 0) + 25.0
        
        deg_res = score_features(degraded)
        if deg_res["score_percent"] < orig_score:
            scored_lower_count += 1
            
        # Norms prediction for comment_ratio
        ptype = f.get("project_type", "general")
        ptype_code = type_enc.get(ptype, 0)
        ctx = [
            ptype_code,
            f.get("n_repo_files", 1.0),
            f.get("is_test_file", 0.0),
            f.get("is_init_file", 0.0),
            f.get("is_script", 0.0),
            f.get("folder_depth", 0.0),
            f.get("repo_total_loc_log", 0.0),
        ]
        p10_norm = norm_models["comment_ratio"]["p10"].predict([ctx])[0]
        # In degraded, comment_ratio is 0.0. Is 0.0 < p10_norm?
        if 0.0 < p10_norm:
            norms_detected_drop += 1
            
        # Baseline table p10
        base_p10 = baseline_table["comment_ratio"].get(ptype, baseline_table["comment_ratio"]["general"])["p10"]
        if 0.0 < base_p10:
            baseline_detected_drop += 1

    deg_pct = (scored_lower_count / len(sample_clean)) * 100
    norm_pct = (norms_detected_drop / len(sample_clean)) * 100
    base_pct = (baseline_detected_drop / len(sample_clean)) * 100
    
    print(f"Total clean file pairs evaluated: {len(sample_clean)}")
    print(f"Percentage of pairs scored lower by scoring engine after degradation: {deg_pct:.1f}%")
    print(f"Percentage of degraded pairs flagged by Quantile GBM Norms model (comment_ratio < p10): {norm_pct:.1f}%")
    print(f"Percentage of degraded pairs flagged by Baseline Percentile Table (comment_ratio < p10): {base_pct:.1f}%")

    # 3. Mean score_percent of low-star vs reference repos
    print("\n" + "="*60)
    print("3. LOW-STAR VS REFERENCE REPOS COMPARISON (WEAK PROXY)")
    print("="*60)
    
    ref_all = df[df["stars"] >= 1000]
    low_all = df[df["stars"] < 1000]
    
    ref_scores = [score_features(r.to_dict())["score_percent"] for _, r in ref_all.iterrows()]
    low_scores = [score_features(r.to_dict())["score_percent"] for _, r in low_all.iterrows()]
    
    print(f"Reference Repos (>= 1000 stars, n={ref_all['repo'].nunique()} repos, {len(ref_all)} files):")
    print(f"  Mean score_percent: {np.mean(ref_scores):.2f}% (median: {np.median(ref_scores):.2f}%, std: {np.std(ref_scores):.2f})")
    print(f"Low-Star Repos (< 1000 stars, n={low_all['repo'].nunique()} repos, {len(low_all)} files):")
    print(f"  Mean score_percent: {np.mean(low_scores):.2f}% (median: {np.median(low_scores):.2f}%, std: {np.std(low_scores):.2f})")
    diff = np.mean(ref_scores) - np.mean(low_scores)
    print(f"Difference: {diff:+.2f}%")
    print("Note: Stars are only a weak proxy for internal code quality since popular repos often contain older, sprawling scripts, while smaller repos can be concise modern utilities.")

    # 4. Top 20 lowest and 20 highest scoring files
    print("\n" + "="*60)
    print("4. TOP 20 LOWEST AND 20 HIGHEST SCORING FILES (SANITY CHECK)")
    print("="*60)
    
    all_scored = []
    for _, r in df.iterrows():
        f = r.to_dict()
        res = score_features(f)
        all_scored.append({
            "repo": f["repo"],
            "path": f["path"],
            "loc": int(f.get("loc", 0)),
            "score_percent": res["score_percent"],
            "grade": res["grade"],
            "reasons": "; ".join(res["reasons"]) if res["reasons"] else "None",
        })
        
    df_results = pd.DataFrame(all_scored)
    
    print("\n--- 20 LOWEST SCORING FILES ---")
    lowest_20 = df_results.sort_values(by="score_percent", ascending=True).head(20)
    for idx, (_, r) in enumerate(lowest_20.iterrows(), 1):
        print(f"[{idx:>2}] {r['score_percent']:>4.1f}% ({r['grade']}) | {r['repo']}:{r['path']} (LOC: {r['loc']})")
        print(f"     Reasons: {r['reasons']}")
        
    print("\n--- 20 HIGHEST SCORING FILES ---")
    highest_20 = df_results.sort_values(by=["score_percent", "loc"], ascending=[False, False]).head(20)
    for idx, (_, r) in enumerate(highest_20.iterrows(), 1):
        print(f"[{idx:>2}] {r['score_percent']:>4.1f}% ({r['grade']}) | {r['repo']}:{r['path']} (LOC: {r['loc']})")

if __name__ == "__main__":
    main()
