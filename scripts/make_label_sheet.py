"""Sample files to hand-rate -> data/labels/label_sheet.csv
Two people fill label_a / label_b (1-5, see docs/RUBRIC.md). The overlap measures agreement.
Run: python -m scripts.make_label_sheet --n 300
"""
import argparse
import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument("--n", type=int, default=300)
ap.add_argument("--per-repo", type=int, default=5)
a = ap.parse_args()

df = pd.read_csv("data/processed/features.csv")
df = df[(df["loc"] > 15) & (df["parse_error"] == 0)]
parts = [g.sample(min(len(g), a.per_repo), random_state=1) for _, g in df.groupby("repo")]
sample = pd.concat(parts)
sample = sample.sample(min(len(sample), a.n), random_state=1)
sheet = sample[["repo", "path", "loc"]].copy()
sheet["label_a"] = ""
sheet["label_b"] = ""
sheet.to_csv("data/labels/label_sheet.csv", index=False)
print("wrote data/labels/label_sheet.csv with", len(sheet), "files")
