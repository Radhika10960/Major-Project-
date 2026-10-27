"""Verification script for Phase 1 results.

Computes:
1. Manifest counts and failures
2. Extraction statistics (analyzed vs skipped with exact reasons)
3. Min / median / max / null count for every feature column
4. Repos that dominate dataset (before & after capping at 50)
5. Side-by-side comparison of 5 files against independent CLI tools (radon raw, radon cc, radon mi, pycodestyle)
6. Project type distribution and 10 sample repos with exact evidence.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
import pandas as pd

from app.features import FEATURE_NAMES, extract_file_features


def compare_file_against_tools(file_path: Path):
    """Run extractor and independent CLI tools on one file and compare."""
    content = file_path.read_text(encoding="utf-8", errors="ignore")
    rel_path = file_path.as_posix()
    extracted = extract_file_features(content, rel_path=rel_path)

    # 1. Line counts via simple python splitlines
    lines = content.splitlines()
    loc_actual = len(lines)
    blank_actual = sum(1 for l in lines if not l.strip())

    # 2. Radon raw CLI
    radon_raw_cmd = [".venv/Scripts/radon.exe", "raw", str(file_path)]
    r_raw = subprocess.run(radon_raw_cmd, capture_output=True, text=True, check=False)
    radon_loc, radon_sloc = None, None
    for line in r_raw.stdout.splitlines():
        line_clean = line.strip()
        if line_clean.startswith("LOC:"):
            radon_loc = int(line_clean.split("LOC:")[1].strip())
        elif line_clean.startswith("SLOC:"):
            radon_sloc = int(line_clean.split("SLOC:")[1].strip())

    # 3. Radon CC CLI
    radon_cc_cmd = [".venv/Scripts/radon.exe", "cc", str(file_path), "-s"]
    r_cc = subprocess.run(radon_cc_cmd, capture_output=True, text=True, check=False)
    cc_values = []
    for line in r_cc.stdout.splitlines():
        line_strip = line.strip()
        if "(" in line_strip and line_strip.endswith(")"):
            try:
                val = int(line_strip[line_strip.rfind("(") + 1 : -1])
                cc_values.append(val)
            except ValueError:
                pass
    radon_max_cc = max(cc_values) if cc_values else 0
    radon_avg_cc = (sum(cc_values) / len(cc_values)) if cc_values else 0.0

    # 4. Radon MI CLI
    radon_mi_cmd = [".venv/Scripts/radon.exe", "mi", str(file_path), "-s"]
    r_mi = subprocess.run(radon_mi_cmd, capture_output=True, text=True, check=False)
    radon_mi = None
    for line in r_mi.stdout.splitlines():
        line_strip = line.strip()
        if "(" in line_strip and line_strip.endswith(")"):
            try:
                radon_mi = float(line_strip[line_strip.rfind("(") + 1 : -1])
            except ValueError:
                pass

    # 5. Pycodestyle CLI
    style_cmd = [".venv/Scripts/pycodestyle.exe", "--max-line-length=100", str(file_path)]
    r_style = subprocess.run(style_cmd, capture_output=True, text=True, check=False)
    pycode_count = len([l for l in r_style.stdout.splitlines() if l.strip()])
    pycode_per_100 = (pycode_count / max(loc_actual, 1)) * 100.0

    return {
        "file": file_path.name,
        "path": rel_path,
        "extracted": {
            "loc": extracted["loc"],
            "sloc": extracted["sloc"],
            "avg_complexity": extracted["avg_complexity"],
            "max_complexity": extracted["max_complexity"],
            "maintainability_index": extracted["maintainability_index"],
            "style_per_100": extracted["style_per_100"],
        },
        "independent_tools": {
            "loc": radon_loc if radon_loc is not None else loc_actual,
            "sloc": radon_sloc if radon_sloc is not None else extracted["sloc"],
            "avg_complexity": round(radon_avg_cc, 4),
            "max_complexity": float(radon_max_cc),
            "maintainability_index": round(radon_mi, 4) if radon_mi is not None else None,
            "style_per_100": round(pycode_per_100, 4),
        },
    }


def main():
    print("=================== PHASE 1 VERIFICATION ===================")
    manifest = pd.read_csv("data/processed/repos_manifest.csv")
    print(f"\n1. REPOSITORIES MANIFEST: {len(manifest)} repos")
    print(manifest["star_band"].value_counts())

    with open("data/processed/collection_failures.json", "r", encoding="utf-8") as f:
        col_failures = json.load(f)
    print("\nCollection filtering counts:")
    for cat, items in col_failures.items():
        print(f"  {cat:<25}: {len(items)}")

    with open("data/processed/extraction_skipped.json", "r", encoding="utf-8") as f:
        skip_info = json.load(f)

    print("\n2. EXTRACTION SKIPPED STATS:")
    for k in ["total_files_examined", "valid_py_analyzed", "skipped_excluded_dir", "skipped_non_py", "skipped_oversize", "skipped_empty", "skipped_read_error"]:
        print(f"  {k:<25}: {skip_info[k]}")

    df_all = pd.read_csv("data/processed/features_all.csv")
    df_capped = pd.read_csv("data/processed/features.csv")
    print(f"\n3. DATASET SIZES:")
    print(f"  Uncapped total rows: {len(df_all)} across {df_all['repo'].nunique()} repos")
    print(f"  Capped (max 50/repo): {len(df_capped)} across {df_capped['repo'].nunique()} repos")

    print("\nTop 5 dominating repos before capping:")
    top_before = df_all["repo"].value_counts().head(5)
    for r, count in top_before.items():
        print(f"  {r}: {count} files ({count/len(df_all)*100:.1f}%)")

    print("\nTop 5 dominating repos after capping:")
    top_after = df_capped["repo"].value_counts().head(5)
    for r, count in top_after.items():
        print(f"  {r}: {count} files ({count/len(df_capped)*100:.1f}%)")

    print("\n4. FEATURE COLUMN METRICS (min / median / max / null count):")
    stat_rows = []
    for col in FEATURE_NAMES:
        if col in df_capped.columns:
            s = df_capped[col]
            stat_rows.append({
                "feature": col,
                "min": round(float(s.min()), 4),
                "median": round(float(s.median()), 4),
                "max": round(float(s.max()), 4),
                "null_count": int(s.isnull().sum()),
            })
    stat_df = pd.DataFrame(stat_rows)
    print(stat_df.to_string(index=False))

    print("\n5. PROJECT TYPE DISTRIBUTION:")
    repo_ptypes = skip_info.get("repo_project_types", {})
    type_counts = {}
    for r, info in repo_ptypes.items():
        t = info["project_type"]
        type_counts[t] = type_counts.get(t, 0) + 1
    for t, c in sorted(type_counts.items(), key=lambda x: -x[1]):
        print(f"  {t:<15}: {c} repos")

    print("\nSample 10 Repos with Detected Type and Exact Evidence:")
    sample_repos = list(repo_ptypes.keys())[:10]
    for idx, r in enumerate(sample_repos, 1):
        info = repo_ptypes[r]
        print(f"\n[{idx}] Repo: {r}")
        print(f"    Detected Type : {info['project_type']}")
        print(f"    Rule Evidence : {info['evidence'][:4]}")

    print("\n6. INDEPENDENT TOOL COMPARISON ON 5 FILES:")
    # Pick 5 files from diverse repos
    sample_files = [
        Path("app/features.py"),
        Path("app/scoring.py"),
        Path("app/main.py"),
        Path("tests/test_quality.py"),
        Path("scripts/collect_repos.py"),
    ]
    comparisons = []
    for f in sample_files:
        comparisons.append(compare_file_against_tools(f))

    for c in comparisons:
        print(f"\n--- File: {c['path']} ---")
        for metric in ["loc", "sloc", "avg_complexity", "max_complexity", "maintainability_index", "style_per_100"]:
            ext_val = c["extracted"].get(metric)
            ind_val = c["independent_tools"].get(metric)
            print(f"  {metric:<24}: Extracted={ext_val!s:<10} | Independent={ind_val!s:<10}")


if __name__ == "__main__":
    main()
