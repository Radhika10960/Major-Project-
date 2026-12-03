"""Collect a varied set of Python repos from GitHub for the training dataset.

Features:
- Sub-range sampling to prevent star distribution skew
- Strict separation of license drop reasons: missing_license vs non_permissive_license
- Rate-limit aware with automatic backoff
- Shallow clone with Windows longpath safety
- Enforces minimum 5 .py files
- Produces data/processed/repos_manifest.csv
"""
from __future__ import annotations

import argparse
import csv
import datetime
import json
import os
import random
import shutil
import stat
import subprocess
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

from app.features import should_analyze

load_dotenv()

# Star bands definition with sub-ranges to prevent top-edge skew
# (band_label, list of (sub_range_query, target_repos_for_subrange))
SUB_RANGE_CONFIG = {
    ">5000": [
        ("stars:>5000", 24),
    ],
    "1000-5000": [
        ("stars:1000..5000", 24),
    ],
    "100-1000": [
        ("stars:100..200", 5),
        ("stars:201..400", 5),
        ("stars:401..600", 5),
        ("stars:601..800", 5),
        ("stars:801..1000", 4),
    ],
    "10-100": [
        ("stars:10..20", 5),
        ("stars:21..40", 5),
        ("stars:41..60", 5),
        ("stars:61..80", 5),
        ("stars:81..100", 4),
    ],
    "0-10": [
        ("stars:0", 5),
        ("stars:1", 5),
        ("stars:2..3", 5),
        ("stars:4..6", 5),
        ("stars:7..10", 4),
    ],
}

TOPIC_QUERIES = [
    "topic:machine-learning OR topic:data-science OR topic:deep-learning",
    "topic:cli OR topic:terminal",
    "topic:game OR topic:pygame",
    "topic:web OR topic:fastapi OR topic:django OR topic:flask",
    "topic:library OR topic:utility OR topic:tools",
    "",  # general
]

PERMITTED_LICENSES = {
    "mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause",
    "gpl-2.0", "gpl-3.0", "lgpl-2.1", "lgpl-3.0", "agpl-3.0",
    "mpl-2.0", "unlicense", "cc0-1.0", "isc", "artistic-2.0",
    "epl-2.0", "bsl-1.0",
}

OUT_DIR = Path("data/repos")
PROCESSED_DIR = Path("data/processed")
MANIFEST_FILE = PROCESSED_DIR / "repos_manifest.csv"
FAILURES_FILE = PROCESSED_DIR / "collection_failures.json"


def on_rm_error(func, path, exc_info):
    """Handle Windows read-only git pack files during deletion."""
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        pass


def safe_rmtree(path: Path):
    if path.exists():
        shutil.rmtree(path, onerror=on_rm_error)


def count_py_files(repo_path: Path) -> int:
    count = 0
    try:
        for p in repo_path.rglob("*.py"):
            try:
                rel = p.relative_to(repo_path).as_posix()
                if should_analyze(rel):
                    count += 1
            except Exception:
                continue
    except Exception:
        pass
    return count


def check_rate_limit(response: requests.Response):
    remaining = response.headers.get("x-ratelimit-remaining")
    reset_ts = response.headers.get("x-ratelimit-reset")
    if remaining is not None:
        rem = int(remaining)
        if rem <= 2:
            wait = max(int(reset_ts) - int(time.time()) + 2, 5) if reset_ts else 60
            print(f"[RateLimit] Low remaining ({rem}). Sleeping {wait}s...")
            time.sleep(wait)
    if response.status_code == 403 and "rate limit" in response.text.lower():
        wait = max(int(reset_ts) - int(time.time()) + 2, 60) if reset_ts else 60
        print(f"[RateLimit] Hit limit (403). Sleeping {wait}s...")
        time.sleep(wait)


def save_manifest(rows: list[dict]):
    fieldnames = ["full_name", "stars", "license", "commit_sha", "clone_date", "n_py_files", "star_band"]
    MANIFEST_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST_FILE, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--recollect-lower-bands", action="store_true", default=True,
                        help="Re-collect 100-1000, 10-100, and 0-10 with sub-range sampling")
    args = parser.parse_args()

    token = os.getenv("GITHUB_TOKEN")
    if not token or not token.strip():
        raise RuntimeError("GITHUB_TOKEN is missing in environment / .env.")

    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token.strip()}",
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    # Load existing manifest
    manifest_rows: list[dict] = []
    collected_names: set[str] = set()

    if MANIFEST_FILE.exists():
        with open(MANIFEST_FILE, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                manifest_rows.append(row)
                collected_names.add(row["full_name"])

    # If recollecting lower bands, purge the old lower band entries
    bands_to_refresh = {"100-1000", "10-100", "0-10"} if args.recollect_lower_bands else set()

    kept_rows = []
    for r in manifest_rows:
        band = r.get("star_band", "")
        if band in bands_to_refresh:
            # Delete repo folder on disk
            safe_dir_name = r["full_name"].replace("/", "__")
            repo_path = OUT_DIR / safe_dir_name
            if repo_path.exists():
                safe_rmtree(repo_path)
            collected_names.discard(r["full_name"])
        else:
            kept_rows.append(r)

    manifest_rows = kept_rows
    save_manifest(manifest_rows)
    print(f"Retained {len(manifest_rows)} repos from upper bands (>5000 and 1000-5000).")

    # Track failures with exact categorization
    failures: dict[str, list[dict]] = {
        "missing_license": [],
        "non_permissive_license": [],
        "fork_or_archived": [],
        "size_exceeded": [],
        "clone_failed": [],
        "fewer_than_5_py_files": [],
    }

    # Iterate over bands and sub-ranges
    for band_label, sub_ranges in SUB_RANGE_CONFIG.items():
        # Check current count in manifest for this band
        current_band_repos = [r for r in manifest_rows if r.get("star_band") == band_label]
        target_band_total = sum(target for _, target in sub_ranges)

        if len(current_band_repos) >= target_band_total and band_label not in bands_to_refresh:
            print(f"Band {band_label} already satisfied: {len(current_band_repos)}/{target_band_total}")
            continue

        print(f"\n=================== Processing Star Band: {band_label} ===================")

        for sub_query, sub_target in sub_ranges:
            sub_collected = 0
            print(f"  Sub-range: {sub_query} (Target: {sub_target})")

            # Shuffle topic queries for diversity
            topics_shuffled = list(TOPIC_QUERIES)
            random.shuffle(topics_shuffled)

            for topic in topics_shuffled:
                if sub_collected >= sub_target:
                    break

                q_parts = ["language:python", sub_query, "fork:false", "archived:false", "size:<20000"]
                if topic:
                    q_parts.append(f"({topic})")
                query = " ".join(q_parts)

                # Randomize pages to prevent top-edge clustering
                pages = list(range(1, 11))
                random.shuffle(pages)

                for page in pages:
                    if sub_collected >= sub_target:
                        break

                    try:
                        resp = requests.get(
                            "https://api.github.com/search/repositories",
                            headers=headers,
                            params={"q": query, "per_page": 20, "page": page},
                            timeout=30,
                        )
                        check_rate_limit(resp)
                        if resp.status_code != 200:
                            time.sleep(2)
                            continue

                        items = resp.json().get("items", [])
                        if not items:
                            continue

                        # Shuffle items on page for random spread
                        random.shuffle(items)

                        for repo in items:
                            if sub_collected >= sub_target:
                                break

                            full_name = repo["full_name"]
                            if full_name in collected_names:
                                continue

                            # License check: separate missing vs non-permissive
                            lic_info = repo.get("license")
                            if not lic_info or not lic_info.get("key"):
                                failures["missing_license"].append({"repo": full_name, "reason": "no license"})
                                continue

                            lic_key = lic_info.get("key", "").lower()
                            if lic_key not in PERMITTED_LICENSES:
                                failures["non_permissive_license"].append({"repo": full_name, "license": lic_key})
                                continue

                            # Size check
                            if repo.get("size", 0) > 20000:
                                failures["size_exceeded"].append({"repo": full_name, "size": repo.get("size", 0)})
                                continue

                            # Clone
                            safe_dir_name = full_name.replace("/", "__")
                            dest = OUT_DIR / safe_dir_name
                            if dest.exists():
                                safe_rmtree(dest)

                            clone_url = repo["clone_url"]
                            clone_cmd = [
                                "git", "-c", "core.protectNTFS=false", "-c", "core.longpaths=true",
                                "clone", "--depth", "1", "-q", clone_url, str(dest)
                            ]
                            res = subprocess.run(clone_cmd, capture_output=True, text=True, check=False)
                            if res.returncode != 0:
                                safe_rmtree(dest)
                                failures["clone_failed"].append({"repo": full_name, "error": res.stderr.strip()[:100]})
                                continue

                            n_py = count_py_files(dest)
                            if n_py < 5:
                                safe_rmtree(dest)
                                failures["fewer_than_5_py_files"].append({"repo": full_name, "n_py": n_py})
                                continue

                            # Valid repo
                            sha_res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=dest, capture_output=True, text=True, check=False)
                            commit_sha = sha_res.stdout.strip() if sha_res.returncode == 0 else "unknown"
                            clone_date = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

                            row = {
                                "full_name": full_name,
                                "stars": repo["stargazers_count"],
                                "license": lic_key,
                                "commit_sha": commit_sha,
                                "clone_date": clone_date,
                                "n_py_files": n_py,
                                "star_band": band_label,
                            }
                            manifest_rows.append(row)
                            collected_names.add(full_name)
                            sub_collected += 1
                            save_manifest(manifest_rows)
                            print(f"    [{band_label}|{sub_query}] Saved {full_name} ({repo['stargazers_count']} stars, lic: {lic_key}) - ({sub_collected}/{sub_target})")

                        time.sleep(1)
                    except Exception as ex:
                        print(f"Error querying GitHub: {ex}")
                        time.sleep(2)

    # Save failures
    with open(FAILURES_FILE, "w", encoding="utf-8") as f:
        json.dump(failures, f, indent=2)

    print("\nCollection complete!")
    print(f"Total manifest rows: {len(manifest_rows)}")


if __name__ == "__main__":
    main()
