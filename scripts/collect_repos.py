"""Clone a varied set of Python repos from GitHub for the training dataset.
Usage: GITHUB_TOKEN=xxx python -m scripts.collect_repos --per-band 25
Varied star bands give varied quality (famous libraries -> tiny student projects).
"""
import argparse, os, random, subprocess, time
from pathlib import Path
import requests

BANDS = ["stars:>5000", "stars:1000..5000", "stars:100..1000", "stars:10..100", "stars:0..10"]
OUT = Path("data/repos")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-band", type=int, default=25)
    a = ap.parse_args()
    headers = {"Accept": "application/vnd.github+json"}
    if os.getenv("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    OUT.mkdir(parents=True, exist_ok=True)
    for band in BANDS:
        q = f"language:python {band} size:<20000 archived:false"
        page = random.randint(1, 5)
        r = requests.get("https://api.github.com/search/repositories", headers=headers,
                         params={"q": q, "per_page": a.per_band, "page": page}, timeout=30)
        r.raise_for_status()
        for repo in r.json()["items"]:
            dest = OUT / repo["full_name"].replace("/", "__")
            if dest.exists():
                continue
            print("cloning", repo["full_name"], band)
            subprocess.run(["git", "clone", "--depth", "1", "-q", repo["clone_url"], str(dest)], check=False)
        time.sleep(3)


if __name__ == "__main__":
    main()
