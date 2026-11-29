"""Walk data/repos/*, extract features for every .py file, detect project type,
and save features to data/processed/features.csv (capped at 50 files per repo for training)
and data/processed/features_all.csv (all files).

Tracks exact counts of analyzed and skipped files with specific reasons.
"""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import pandas as pd

from app.features import (
    FEATURE_NAMES,
    EXCLUDED_DIRS,
    MAX_FILE_BYTES,
    add_repo_context,
    extract_file_features,
    is_generated_file,
    should_analyze,
)
from app.project_type import detect_repo_project_type

REPOS_DIR = Path("data/repos")
PROCESSED_DIR = Path("data/processed")
OUT_CAPPED = PROCESSED_DIR / "features.csv"
OUT_ALL = PROCESSED_DIR / "features_all.csv"
SKIPPED_REPORT = PROCESSED_DIR / "extraction_skipped.json"


def main():
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    repo_dirs = sorted(p for p in REPOS_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))

    all_rows = []
    skipped_stats = {
        "total_files_examined": 0,
        "valid_py_analyzed": 0,
        "skipped_excluded_dir": 0,
        "skipped_non_py": 0,
        "skipped_generated": 0,
        "skipped_oversize": 0,
        "skipped_empty": 0,
        "skipped_read_error": 0,
        "per_repo_skipped": {},
    }

    repo_project_types: dict[str, dict] = {}

    print(f"Starting feature extraction across {len(repo_dirs)} repositories...")

    for repo_idx, repo in enumerate(repo_dirs, 1):
        repo_name = repo.name
        ptype_info = detect_repo_project_type(repo)
        repo_project_types[repo_name] = ptype_info
        detected_type = ptype_info["project_type"]

        rows = []
        paths = []
        repo_skipped = {
            "excluded_dir": 0,
            "generated": 0,
            "oversize": 0,
            "empty": 0,
            "read_error": 0,
        }

        # Scan all files in repository
        for f in repo.rglob("*"):
            if not f.is_file():
                continue
            skipped_stats["total_files_examined"] += 1

            rel = f.relative_to(repo).as_posix()
            p = PurePosixPath(rel)

            if p.suffix != ".py":
                skipped_stats["skipped_non_py"] += 1
                continue

            if any(part in EXCLUDED_DIRS for part in p.parts):
                skipped_stats["skipped_excluded_dir"] += 1
                repo_skipped["excluded_dir"] += 1
                continue

            try:
                raw_bytes = f.read_bytes()
            except OSError:
                skipped_stats["skipped_read_error"] += 1
                repo_skipped["read_error"] += 1
                continue

            if len(raw_bytes) > MAX_FILE_BYTES:
                skipped_stats["skipped_oversize"] += 1
                repo_skipped["oversize"] += 1
                continue

            try:
                src = raw_bytes.decode("utf-8", errors="ignore")
            except Exception:
                skipped_stats["skipped_read_error"] += 1
                repo_skipped["read_error"] += 1
                continue

            if not src.strip():
                skipped_stats["skipped_empty"] += 1
                repo_skipped["empty"] += 1
                continue

            if is_generated_file(rel, src):
                skipped_stats["skipped_generated"] += 1
                repo_skipped["generated"] += 1
                continue

            # File is valid
            feats = extract_file_features(src, rel_path=rel)
            # Remove nested dicts from flat row representation for DataFrame
            flat_feats = {k: feats[k] for k in FEATURE_NAMES if k in feats}
            rows.append(flat_feats)
            paths.append(rel)
            skipped_stats["valid_py_analyzed"] += 1

        # Add repo-level context
        add_repo_context(rows)

        for p, r in zip(paths, rows):
            all_rows.append({
                "repo": repo_name,
                "path": p,
                "project_type": detected_type,
                **r
            })

        skipped_stats["per_repo_skipped"][repo_name] = {
            "files_analyzed": len(rows),
            "skipped": repo_skipped,
            "project_type": detected_type,
        }

        if repo_idx % 20 == 0 or repo_idx == len(repo_dirs):
            print(f"[{repo_idx}/{len(repo_dirs)}] Processed {repo_name}: {len(rows)} files ({detected_type})")

    # Save full dataset
    df_all = pd.DataFrame(all_rows)
    df_all.to_csv(OUT_ALL, index=False)
    print(f"\nSaved full dataset: {OUT_ALL} with {len(df_all)} files across {df_all['repo'].nunique()} repos")

    # Cap at 50 files per repo for training to prevent any single repo from dominating
    capped_parts = []
    for repo_name, group in df_all.groupby("repo"):
        if len(group) > 50:
            capped_parts.append(group.sample(50, random_state=42))
        else:
            capped_parts.append(group)
    df_capped = pd.concat(capped_parts).reset_index(drop=True)
    df_capped.to_csv(OUT_CAPPED, index=False)
    print(f"Saved capped dataset (max 50/repo): {OUT_CAPPED} with {len(df_capped)} files across {df_capped['repo'].nunique()} repos")

    # Save skipped stats and repo project types
    skipped_stats["repo_project_types"] = repo_project_types
    with open(SKIPPED_REPORT, "w", encoding="utf-8") as f:
        json.dump(skipped_stats, f, indent=2)
    print(f"Saved skipped statistics and project types to: {SKIPPED_REPORT}")


if __name__ == "__main__":
    main()
