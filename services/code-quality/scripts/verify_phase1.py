"""Comprehensive Verification Script for Phase 1.

Verifies:
1. Manifest star distribution per band (min, median, max)
2. License breakdown: kept licenses vs dropped (missing license vs non-permissive)
3. Extraction statistics and generated files excluded
4. The 15 largest files by loc (with repo, path, max_func_len) and outlier analysis
5. Complete feature column statistics table (all columns included, 0 nulls)
6. Project type distribution overall and inside the reference set (1000+ stars)
7. 10 sample repos with detected type and exact evidence (including previous "library" repos)
8. Independent verification on 5 real files from data/repos for loc, comment_ratio, duplicate_ratio, and docstring_coverage
"""
from __future__ import annotations

import io
import json
import statistics
import tokenize
import ast
import hashlib
from pathlib import Path, PurePosixPath
import pandas as pd

from app.features import FEATURE_NAMES, extract_file_features


def independent_file_metrics(file_path: Path) -> dict:
    """Independently calculate loc, comment_ratio, duplicate_ratio, docstring_coverage
    without calling the extractor functions."""
    raw = file_path.read_bytes()
    content = raw.decode("utf-8", errors="ignore")
    lines = content.splitlines()
    loc = len(lines)
    non_blank = [l for l in lines if l.strip()]

    # 1. Independent comments count
    comment_lines = set()
    try:
        tokens = tokenize.tokenize(io.BytesIO(raw).readline)
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                comment_lines.add(tok.start[0])
    except Exception:
        for idx, line in enumerate(lines, 1):
            if line.strip().startswith("#"):
                comment_lines.add(idx)

    comment_ratio = len(comment_lines) / max(len(non_blank), 1)

    # 2. Independent duplicate ratio (4-line sliding window)
    norm = [l.strip() for l in lines if l.strip() and not l.strip().startswith("#")]
    window = 4
    if len(norm) < window * 2:
        duplicate_ratio = 0.0
    else:
        seen: dict[str, list[int]] = {}
        for i in range(len(norm) - window + 1):
            chunk = "\n".join(norm[i : i + window])
            h = hashlib.md5(chunk.encode("utf-8")).hexdigest()
            seen.setdefault(h, []).append(i)
        dup_indices = set()
        for idxs in seen.values():
            if len(idxs) > 1:
                for i in idxs:
                    dup_indices.update(range(i, i + window))
        duplicate_ratio = len(dup_indices) / len(norm)

    # 3. Independent docstring coverage
    try:
        tree = ast.parse(content)
        defs = [
            n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        ]
        if not defs:
            # When there are no functions or classes, there are no definitions lacking docstrings.
            docstring_cov = 1.0
        else:
            doc_count = sum(1 for n in defs if ast.get_docstring(n) is not None)
            docstring_cov = doc_count / len(defs)
    except Exception:
        docstring_cov = 1.0

    return {
        "loc": float(loc),
        "comment_ratio": round(comment_ratio, 4),
        "duplicate_ratio": round(duplicate_ratio, 4),
        "docstring_coverage": round(docstring_cov, 4),
    }


def main():
    print("=====================================================================")
    print("                      PHASE 1 AUDIT & VERIFICATION                   ")
    print("=====================================================================")

    # 1. Manifest and Star Bands
    manifest = pd.read_csv("data/processed/repos_manifest.csv")
    print("\n--- 1. STAR DISTRIBUTION PER BAND (Verified from repos_manifest.csv) ---")
    band_order = [">5000", "1000-5000", "100-1000", "10-100", "0-10"]
    star_stats = manifest.groupby("star_band")["stars"].agg(
        Count="count", Min="min", Median="median", Max="max"
    ).reindex(band_order)
    print(star_stats.to_string())

    # 2. License Breakdown
    print("\n--- 2. LICENSE BREAKDOWN ---")
    print("Kept Licenses in Dataset (120 repos):")
    print(manifest["license"].value_counts().to_string())

    with open("data/processed/collection_failures.json", "r", encoding="utf-8") as f:
        failures = json.load(f)

    print("\nDropped Repositories by Reason:")
    print(f"  Missing License (no license file or header) : {len(failures.get('missing_license', []))}")
    print(f"  Non-Permissive / Unrecognized License        : {len(failures.get('non_permissive_license', []))}")
    print(f"  Fewer than 5 Python files after cloning     : {len(failures.get('fewer_than_5_py_files', []))}")
    print(f"  Size Exceeded (>20MB)                       : {len(failures.get('size_exceeded', []))}")
    print(f"  Clone Failed                                : {len(failures.get('clone_failed', []))}")

    if failures.get("non_permissive_license"):
        non_perm_licenses = {}
        for item in failures["non_permissive_license"]:
            lic = item.get("license", "unknown")
            non_perm_licenses[lic] = non_perm_licenses.get(lic, 0) + 1
        print("  Non-permissive licenses encountered:", non_perm_licenses)

    # 3. Extraction & Generated Files
    with open("data/processed/extraction_skipped.json", "r", encoding="utf-8") as f:
        skipped = json.load(f)

    print("\n--- 3. EXTRACTION AND GENERATED FILES ---")
    print(f"  Total Files Examined        : {skipped['total_files_examined']}")
    print(f"  Valid Python Files Analyzed : {skipped['valid_py_analyzed']}")
    print(f"  Skipped Non-Python Files    : {skipped['skipped_non_py']}")
    print(f"  Skipped Excluded Directories: {skipped['skipped_excluded_dir']}")
    print(f"  Skipped Generated Files     : {skipped.get('skipped_generated', 0)}")
    print(f"  Skipped Empty Files         : {skipped['skipped_empty']}")
    print(f"  Skipped Oversize (>1MB)     : {skipped['skipped_oversize']}")
    print(f"  Skipped Read/Encoding Errors: {skipped['skipped_read_error']}")

    df_all = pd.read_csv("data/processed/features_all.csv")
    df_capped = pd.read_csv("data/processed/features.csv")

    print(f"\nDataset Size (Uncapped) : {len(df_all)} files across {df_all['repo'].nunique()} repos")
    print(f"Dataset Size (Capped)   : {len(df_capped)} files across {df_capped['repo'].nunique()} repos")
    print("Cap Method: Seeded random sample (random_state=42) of max 50 files per repo.")

    # 4. Outliers & 15 Largest Files
    print("\n--- 4. TOP 15 LARGEST FILES BY LOC (Outlier Audit) ---")
    top15 = df_all.sort_values(by="loc", ascending=False).head(15)
    outlier_table = top15[["repo", "path", "loc", "max_func_len", "avg_complexity", "docstring_coverage"]]
    print(outlier_table.to_string(index=False))

    # 5. Full Feature Statistics Table
    print("\n--- 5. COMPLETE FEATURE STATISTICS TABLE (Capped Training Dataset, n={}) ---".format(len(df_capped)))
    stat_rows = []
    for col in FEATURE_NAMES:
        if col in df_capped.columns:
            s = df_capped[col]
            stat_rows.append({
                "Feature": col,
                "Min": round(float(s.min()), 4),
                "Median": round(float(s.median()), 4),
                "Max": round(float(s.max()), 4),
                "Null Count": int(s.isnull().sum()),
            })
    stat_df = pd.DataFrame(stat_rows)
    print(stat_df.to_string(index=False))

    # 6. Project Type Distribution (Overall and Reference Set)
    print("\n--- 6. PROJECT TYPE DISTRIBUTION ---")
    repo_ptypes = skipped.get("repo_project_types", {})
    all_type_counts = {}
    for r, info in repo_ptypes.items():
        t = info["project_type"]
        all_type_counts[t] = all_type_counts.get(t, 0) + 1

    print("Overall Distribution (All 120 Repos):")
    for t in ["web", "library", "data_ml", "cli", "game", "general"]:
        print(f"  {t:<12}: {all_type_counts.get(t, 0):>3} repos")

    # Reference Set (1000+ stars: >5000 and 1000-5000 bands = 48 repos)
    ref_repos = set(manifest[manifest["stars"] >= 1000]["full_name"].str.replace("/", "__"))
    ref_type_counts = {}
    for r in ref_repos:
        if r in repo_ptypes:
            t = repo_ptypes[r]["project_type"]
            ref_type_counts[t] = ref_type_counts.get(t, 0) + 1

    print(f"\nReference Set Distribution (Repos with 1000+ stars, n={len(ref_repos)}):")
    for t in ["web", "library", "data_ml", "cli", "game", "general"]:
        cnt = ref_type_counts.get(t, 0)
        status = "QUALIFIES (>=15)" if cnt >= 15 else "FALLS BACK TO 'general' (<15)"
        print(f"  {t:<12}: {cnt:>3} repos  -->  {status}")

    # 7. Sample 10 Repos with Evidence
    print("\n--- 7. 10 SAMPLE REPOSITORIES WITH DETECTED TYPE & EVIDENCE ---")
    sample_repos = list(repo_ptypes.keys())[:10]
    for idx, r in enumerate(sample_repos, 1):
        info = repo_ptypes[r]
        print(f"\n[{idx}] {r}")
        print(f"    Type: {info['project_type']}")
        print(f"    Evidence: {info['evidence'][:4]}")

    # 8. Independent Verification on 5 Files from data/repos
    print("\n--- 8. INDEPENDENT VERIFICATION ON 5 FILES FROM data/repos ---")
    # Select 5 real files from different repos in data/repos
    target_files = [
        Path("data/repos/pallets__flask/src/flask/app.py"),
        Path("data/repos/fastapi__sqlmodel/sqlmodel/main.py"),
        Path("data/repos/tornadoweb__tornado/tornado/web.py"),
        Path("data/repos/bottlepy__bottle/bottle.py"),
        Path("data/repos/coleifer__peewee/peewee.py"),
    ]

    # If any file doesn't exist, pick the first 5 existing .py files from 5 distinct repos
    verified_files = []
    for tf in target_files:
        if tf.exists():
            verified_files.append(tf)

    if len(verified_files) < 5:
        # Fallback to discover 5 files from distinct repos
        found_repos = set()
        for py_path in Path("data/repos").rglob("*.py"):
            parts = py_path.parts
            if len(parts) > 2 and parts[1] not in found_repos:
                found_repos.add(parts[1])
                verified_files.append(py_path)
                if len(verified_files) == 5:
                    break

    for vf in verified_files:
        content = vf.read_text(encoding="utf-8", errors="ignore")
        ext = extract_file_features(content, rel_path=vf.as_posix())
        ind = independent_file_metrics(vf)

        print(f"\nFile: {vf.as_posix()}")
        print(f"  {'Metric':<22} | {'Extractor':<12} | {'Independent':<12} | Match")
        print("  " + "-" * 55)
        for m in ["loc", "comment_ratio", "duplicate_ratio", "docstring_coverage"]:
            val_ext = ext[m]
            val_ind = ind[m]
            match_str = "YES" if abs(val_ext - val_ind) < 1e-3 else "DIFF"
            print(f"  {m:<22} | {val_ext:<12} | {val_ind:<12} | {match_str}")


if __name__ == "__main__":
    main()
