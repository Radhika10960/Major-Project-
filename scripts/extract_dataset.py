"""Walk data/repos/*, extract features for every .py file -> data/processed/features.csv
Run: python -m scripts.extract_dataset
"""
from pathlib import Path
import pandas as pd
from app.features import add_repo_context, extract_file_features, should_analyze

REPOS, OUT = Path("data/repos"), Path("data/processed/features.csv")


def main():
    all_rows = []
    for repo in sorted(p for p in REPOS.iterdir() if p.is_dir()):
        rows, paths = [], []
        for f in repo.rglob("*.py"):
            rel = f.relative_to(repo).as_posix()
            try:
                src = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if should_analyze(rel, src):
                rows.append(extract_file_features(src)); paths.append(rel)
        add_repo_context(rows)
        for p, r in zip(paths, rows):
            all_rows.append({"repo": repo.name, "path": p, **r})
        print(f"{repo.name}: {len(rows)} files")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(all_rows).to_csv(OUT, index=False)
    print("saved", OUT, len(all_rows), "rows")


if __name__ == "__main__":
    main()
