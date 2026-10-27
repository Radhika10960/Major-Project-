"""Collect a varied set of Python repos from GitHub for the training dataset.

Usage:
    python -m scripts.collect_repos --target-total 120

Respects GitHub rate limits, filters by license, ensures at least 5 .py files,
and produces data/processed/repos_manifest.csv.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

from app.features import should_analyze

load_dotenv()

STAR_BANDS = [
    (">5000", ">5000"),
    ("1000..5000", "1000-5000"),
    ("100..1000", "100-1000"),
    ("10..100", "10-100"),
    ("0..10", "0-10"),
]

TOPIC_QUERIES = [
    "web OR fastapi OR flask OR django",
    "machine-learning OR data-science OR deep-learning",
    "game OR pygame",
    "cli OR terminal",
    "library OR utility OR tools",
    "",  # general fallback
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
            print(f"[RateLimit] Approaching limit (remaining: {rem}). Sleeping {wait}s...")
            time.sleep(wait)
    if response.status_code == 403 and "rate limit" in response.text.lower():
        wait = max(int(reset_ts) - int(time.time()) + 2, 60) if reset_ts else 60
        print(f"[RateLimit] Hit limit (403). Sleeping {wait}s...")
        time.sleep(wait)


def load_manifest() -> tuple[list[dict], set[str], dict[str, int]]:
    manifest_rows: list[dict] = []
    collected_names: set[str] = set()
    band_counts: dict[str, int] = {band_label: 0 for _, band_label in STAR_BANDS}

    if MANIFEST_FILE.exists():
        with open(MANIFEST_FILE, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                manifest_rows.append(row)
                collected_names.add(row["full_name"])
                band = row.get("star_band", "")
                if band in band_counts:
                    band_counts[band] += 1
    return manifest_rows, collected_names, band_counts


def save_manifest(rows: list[dict]):
    fieldnames = ["full_name", "stars", "license", "commit_sha", "clone_date", "n_py_files", "star_band"]
    MANIFEST_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST_FILE, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target-total", type=int, default=120)
    parser.add_argument("--per-band", type=int, default=None)
    args = parser.parse_args()

    token = os.getenv("GITHUB_TOKEN")
    if not token or not token.strip():
        raise RuntimeError("GITHUB_TOKEN is missing in environment / .env. Please provide a valid GitHub token.")

    target_per_band = args.per_band if args.per_band is not None else (args.target_total // len(STAR_BANDS))
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token.strip()}",
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    manifest_rows, collected_names, band_counts = load_manifest()
    print(f"Initial status: {len(collected_names)} repos already collected. Counts: {band_counts}")

    failures: dict[str, list[dict]] = {
        "license_dropped": [],
        "fork_or_archived": [],
        "size_exceeded": [],
        "clone_failed": [],
        "fewer_than_5_py_files": [],
    }

    if FAILURES_FILE.exists():
        try:
            with open(FAILURES_FILE, "r", encoding="utf-8") as f:
                failures.update(json.load(f))
        except Exception:
            pass

    queries_used: list[str] = []

    for star_range, band_label in STAR_BANDS:
        current_count = band_counts[band_label]
        if current_count >= target_per_band:
            print(f"Band {band_label} already satisfied: {current_count}/{target_per_band}")
            continue

        print(f"\n=== Processing Star Band: {band_label} (Target: {target_per_band}, Current: {current_count}) ===")

        for topic in TOPIC_QUERIES:
            if band_counts[band_label] >= target_per_band:
                break

            q_parts = ["language:python", f"stars:{star_range}", "fork:false", "archived:false", "size:<20000"]
            if topic:
                q_parts.append(f"({topic})")
            query = " ".join(q_parts)
            queries_used.append(query)

            for page in range(1, 11):
                if band_counts[band_label] >= target_per_band:
                    break

                try:
                    resp = requests.get(
                        "https://api.github.com/search/repositories",
                        headers=headers,
                        params={"q": query, "per_page": 30, "page": page, "sort": "stars", "order": "desc"},
                        timeout=30,
                    )
                    check_rate_limit(resp)
                    if resp.status_code != 200:
                        print(f"Search API returned {resp.status_code} for query: {query}")
                        time.sleep(3)
                        continue

                    items = resp.json().get("items", [])
                    if not items:
                        break  # No more items for this query

                    for repo in items:
                        if band_counts[band_label] >= target_per_band:
                            break

                        full_name = repo["full_name"]
                        if full_name in collected_names:
                            continue

                        # Check fork / archived
                        if repo.get("fork") or repo.get("archived"):
                            failures["fork_or_archived"].append({"repo": full_name, "reason": "fork or archived"})
                            continue

                        # Check size
                        if repo.get("size", 0) > 20000:
                            failures["size_exceeded"].append({"repo": full_name, "size": repo.get("size", 0)})
                            continue

                        # Check license
                        lic_info = repo.get("license")
                        lic_key = lic_info.get("key", "").lower() if lic_info else None
                        if not lic_key or lic_key not in PERMITTED_LICENSES:
                            failures["license_dropped"].append({"repo": full_name, "license": lic_key or "none"})
                            continue

                        # Destination path safe for Windows
                        safe_dir_name = full_name.replace("/", "__")
                        dest = OUT_DIR / safe_dir_name

                        if dest.exists() and full_name in collected_names:
                            continue
                        elif dest.exists() and full_name not in collected_names:
                            safe_rmtree(dest)

                        clone_url = repo["clone_url"]
                        print(f"[{band_label}] Cloning {full_name} (stars: {repo['stargazers_count']}, lic: {lic_key})...")
                        clone_cmd = [
                            "git", "-c", "core.protectNTFS=false", "-c", "core.longpaths=true",
                            "clone", "--depth", "1", "-q", clone_url, str(dest)
                        ]
                        res = subprocess.run(clone_cmd, capture_output=True, text=True, check=False)
                        if res.returncode != 0:
                            safe_rmtree(dest)
                            failures["clone_failed"].append({"repo": full_name, "error": res.stderr.strip()[:200]})
                            print(f"  Clone failed for {full_name}: {res.stderr.strip()[:80]}")
                            continue

                        n_py = count_py_files(dest)
                        if n_py < 5:
                            safe_rmtree(dest)
                            failures["fewer_than_5_py_files"].append({"repo": full_name, "n_py": n_py})
                            print(f"  Skipping {full_name}: only {n_py} .py files")
                            continue

                        # Get commit SHA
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
                        band_counts[band_label] += 1
                        save_manifest(manifest_rows)
                        print(f"  Saved {full_name} ({band_counts[band_label]}/{target_per_band} in {band_label})")

                    time.sleep(2)
                except Exception as ex:
                    print(f"Error querying GitHub: {ex}")
                    time.sleep(3)

    # Save failures report
    with open(FAILURES_FILE, "w", encoding="utf-8") as f:
        json.dump(failures, f, indent=2)

    # Summary
    print("\n================== COLLECTION SUMMARY ==================")
    print(f"Total collected: {len(manifest_rows)}")
    for _, band_label in STAR_BANDS:
        print(f"  Band {band_label:>10}: {band_counts[band_label]} repos")

    print("\nFailures / Filtered count:")
    for category, items in failures.items():
        print(f"  {category:<25}: {len(items)}")

    print(f"\nManifest saved to: {MANIFEST_FILE}")
    print(f"Failures recorded in: {FAILURES_FILE}")


if __name__ == "__main__":
    main()
