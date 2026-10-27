"""Rule-based scoring + ML model wrapper.

The rule-based scorer works from day one and also produces the human-readable
reasons. Once a model is trained, it replaces the number but keeps the reasons.
"""
from __future__ import annotations

import math
from pathlib import Path

import joblib

from .features import FEATURE_NAMES, add_repo_context, extract_file_features, should_analyze

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "quality_model.joblib"


def grade(score: float) -> str:
    return "A" if score >= 85 else "B" if score >= 70 else "C" if score >= 55 else "D" if score >= 40 else "F"


def rule_based_score(f: dict) -> tuple[float, list[dict]]:
    score, issues = 100.0, []

    def hit(metric: str, penalty: float, severity: str, msg: str):
        nonlocal score
        penalty = round(penalty, 1)
        if penalty > 0:
            score -= penalty
            issues.append({"metric": metric, "severity": severity, "penalty": penalty, "message": msg})

    if f["parse_error"]:
        hit("parse_error", 50, "high", "File has a syntax error and could not be parsed.")
        return max(score, 0.0), issues
    if f["loc"] > 500:
        hit("loc", min(20, (f["loc"] - 500) / 50), "medium", f"File is {int(f['loc'])} lines long; consider splitting it.")
    if f["loc"] > 200 and f["loc_vs_repo_median"] > 4:
        hit("loc_vs_repo_median", 8, "medium", f"File is {f['loc_vs_repo_median']:.1f}x longer than the median file in this project.")
    if f["sloc"] > 30 and f["comment_ratio"] < 0.05:
        hit("comment_ratio", 20 if f["comment_ratio"] < 0.02 else 12, "medium",
            f"Only {f['comment_ratio']*100:.1f}% of lines are comments (healthy range is roughly 5-25%).")
    if f["docstring_coverage"] < 0.5:
        hit("docstring_coverage", 10 * (1 - f["docstring_coverage"]), "low",
            f"Only {f['docstring_coverage']*100:.0f}% of functions/classes have docstrings.")
    if f["style_per_100"] > 5:
        hit("style_per_100", min(20, f["style_per_100"]), "medium",
            f"{f['style_per_100']:.1f} formatting violations per 100 lines (PEP8).")
    if f["max_func_len"] > 60:
        hit("max_func_len", min(15, (f["max_func_len"] - 60) / 10), "medium",
            f"Longest function is {int(f['max_func_len'])} lines; break it into smaller functions.")
    if f["max_complexity"] > 10:
        hit("max_complexity", min(15, f["max_complexity"] - 10), "high",
            f"Highest cyclomatic complexity is {int(f['max_complexity'])} (above 10 is hard to test).")
    if f["max_nesting"] > 4:
        hit("max_nesting", min(10, 5 * (f["max_nesting"] - 4)), "medium",
            f"Code is nested {int(f['max_nesting'])} levels deep.")
    if f["duplicate_ratio"] > 0.1:
        hit("duplicate_ratio", min(15, f["duplicate_ratio"] * 50), "medium",
            f"{f['duplicate_ratio']*100:.0f}% of the code is duplicated.")
    if f["naming_violation_ratio"] > 0.2:
        hit("naming_violation_ratio", 8, "low", "Many function/class names do not follow Python naming conventions.")
    if f["unused_imports"] > 0:
        hit("unused_imports", min(5, f["unused_imports"]), "low", f"{int(f['unused_imports'])} unused import(s).")
    if f["bare_excepts"] > 0:
        hit("bare_excepts", min(6, 3 * f["bare_excepts"]), "medium", "Bare `except:` hides errors; catch specific exceptions.")
    return max(score, 0.0), issues


class QualityScorer:
    def __init__(self, model_path: Path = MODEL_PATH):
        self.bundle = joblib.load(model_path) if Path(model_path).exists() else None

    @property
    def model_used(self) -> str:
        return self.bundle["name"] if self.bundle else "rule_based"

    def _model_score(self, f: dict) -> float:
        x = [[f[k] for k in self.bundle["features"]]]
        pred = float(self.bundle["model"].predict(x)[0])          # 1-5 scale
        return max(0.0, min(100.0, (pred - 1) / 4 * 100))

    def score_file(self, f: dict) -> dict:
        rule_score, issues = rule_based_score(f)
        score = self._model_score(f) if self.bundle else rule_score
        return {"score": round(score, 1), "rule_score": round(rule_score, 1),
                "grade": grade(score), "issues": issues}

    def score_repo(self, files: list[dict]) -> dict:
        """files: [{'path': str, 'content': str}]"""
        rows, paths = [], []
        for fl in files:
            if should_analyze(fl["path"], fl["content"]):
                rows.append(extract_file_features(fl["content"]))
                paths.append(fl["path"])
        add_repo_context(rows)
        results = []
        for path, feats in zip(paths, rows):
            r = self.score_file(feats)
            r.update(path=path, loc=int(feats["loc"]), metrics={k: round(float(feats[k]), 3) for k in FEATURE_NAMES})
            results.append(r)
        if not results:
            return {"repo_score": None, "grade": None, "model_used": self.model_used,
                    "files_analyzed": 0, "files": [], "summary": {}}
        weights = [math.sqrt(max(r["metrics"]["sloc"], 1)) for r in results]
        repo_score = sum(r["score"] * w for r, w in zip(results, weights)) / sum(weights)
        worst = sorted(results, key=lambda r: r["score"])[:5]
        return {
            "repo_score": round(repo_score, 1), "grade": grade(repo_score),
            "model_used": self.model_used, "files_analyzed": len(results),
            "summary": {
                "total_loc": sum(r["loc"] for r in results),
                "avg_comment_ratio": round(sum(r["metrics"]["comment_ratio"] for r in results) / len(results), 3),
                "avg_style_per_100": round(sum(r["metrics"]["style_per_100"] for r in results) / len(results), 2),
                "files_needing_attention": [{"path": r["path"], "score": r["score"]} for r in worst if r["score"] < 70],
            },
            "files": sorted(results, key=lambda r: r["score"]),
        }
