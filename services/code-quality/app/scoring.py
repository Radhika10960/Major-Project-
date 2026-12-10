"""Rule-based scoring engine — Phase 2 design.

Score uses EXACTLY five metrics (file length, comment ratio, duplicate ratio,
style violations per 100 lines, docstring coverage).  Everything else is in
reviewer_facts and MUST NOT change the numeric score.

Grade thresholds (chosen by us — see docs/RESULTS.md for rationale):
    A : 85 – 100
    B : 70 – 84.9
    C : 50 – 69.9
    D :  0 – 49.9

There is no F grade.  Files that cannot be parsed are returned as "unscored"
with a plain-English reason rather than receiving score 0.

Only deviations in the bad direction lose points.  A high comment ratio or
100 % docstring coverage never costs anything.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Literal

import joblib

from .features import (
    FEATURE_NAMES,
    REVIEWER_FACTS,
    SCORED_METRICS,
    add_repo_context,
    extract_file_features,
    should_analyze,
)

# ---------------------------------------------------------------------------
# Grade configuration — single source of truth
# ---------------------------------------------------------------------------
GRADE_THRESHOLDS: list[tuple[float, str]] = [
    (85.0, "A"),
    (70.0, "B"),
    (50.0, "C"),
    (0.0,  "D"),
]


def grade(score_percent: float) -> str:
    """Return letter grade (A/B/C/D) for a 0-100 score_percent."""
    for cutoff, letter in GRADE_THRESHOLDS:
        if score_percent >= cutoff:
            return letter
    return "D"


# ---------------------------------------------------------------------------
# Penalty helpers — only the five scored metrics
# ---------------------------------------------------------------------------

def _loc_penalty(f: dict) -> tuple[float, str | None]:
    """Penalty for file length.  Only fires when too long — never when short."""
    loc = f["loc"]
    loc_vs_median = f.get("loc_vs_repo_median", 1.0)
    if loc > 500:
        pen = min(25.0, (loc - 500) / 40.0)
        return round(pen, 1), (
            f"File is {int(loc)} lines long; consider splitting it into smaller modules."
        )
    if loc > 200 and loc_vs_median > 4.0:
        return 8.0, (
            f"File is {loc_vs_median:.1f}× longer than the median file in this repo "
            f"({int(loc)} vs median)."
        )
    return 0.0, None


def _comment_ratio_penalty(f: dict) -> tuple[float, str | None]:
    """Penalty only when comment ratio is too low (never too high)."""
    sloc = f.get("sloc", 0.0)
    ratio = f["comment_ratio"]
    if sloc < 30:
        # Very small files — no penalty
        return 0.0, None
    if ratio < 0.02:
        return 20.0, (
            f"Only {ratio * 100:.1f}% of lines are comments — almost none. "
            "Aim for at least 5% for readability."
        )
    if ratio < 0.05:
        return 12.0, (
            f"Only {ratio * 100:.1f}% of lines are comments "
            "(healthy range is 5–25%)."
        )
    return 0.0, None


def _duplicate_ratio_penalty(f: dict) -> tuple[float, str | None]:
    """Penalty only when too much code is duplicated."""
    dup = f["duplicate_ratio"]
    if dup > 0.25:
        return min(25.0, round(dup * 60, 1)), (
            f"{dup * 100:.0f}% of code is duplicated — extract shared logic."
        )
    if dup > 0.10:
        return min(15.0, round(dup * 50, 1)), (
            f"{dup * 100:.0f}% of code is duplicated."
        )
    return 0.0, None


def _style_penalty(f: dict) -> tuple[float, str | None]:
    """Penalty only when PEP8 violations exceed 5 per 100 lines.

    Continuous and monotonically non-decreasing:
      - <= 5.0 violations/100 LOC -> 0.0
      - > 5.0  violations/100 LOC -> min(25.0, round(sph, 1))
    """
    sph = f["style_per_100"]
    if sph <= 5.0:
        return 0.0, None
    pen = min(25.0, round(sph, 1))
    if sph > 20.0:
        return pen, (
            f"{sph:.1f} PEP8 violations per 100 lines — formatting needs significant work."
        )
    return pen, (
        f"{sph:.1f} PEP8 formatting violations per 100 lines."
    )


def _docstring_penalty(f: dict) -> tuple[float, str | None]:
    """Penalty only when docstring coverage is below 50 % (never penalise high coverage)."""
    cov = f["docstring_coverage"]
    if cov < 0.5:
        pen = round(10.0 * (1.0 - cov), 1)
        return pen, (
            f"Only {cov * 100:.0f}% of functions/classes have docstrings "
            "(aim for 50%+)."
        )
    return 0.0, None


# Ordered list of (metric_name, penalty_fn) — determines sub-score keys in response
_PENALTY_FNS: list[tuple[str, callable]] = [
    ("file_length",       _loc_penalty),
    ("comment_ratio",     _comment_ratio_penalty),
    ("duplicate_ratio",   _duplicate_ratio_penalty),
    ("style_violations",  _style_penalty),
    ("docstring_coverage", _docstring_penalty),
]


# ---------------------------------------------------------------------------
# Core scoring function (stateless, no ML)
# ---------------------------------------------------------------------------

# Informational structure warning thresholds (do NOT affect score_percent)
STRUCTURE_WARNING_THRESHOLDS = {
    "max_complexity": 15,
    "max_func_len": 80,
    "max_nesting": 4,
}


def compute_structure_warnings(f: dict) -> list[str]:
    """Return informational structure warnings. Must NOT change score_percent."""
    warnings: list[str] = []
    max_cc = f.get("max_complexity", 0.0)
    max_flen = f.get("max_func_len", 0.0)
    max_nest = f.get("max_nesting", 0.0)
    if max_cc > STRUCTURE_WARNING_THRESHOLDS["max_complexity"]:
        warnings.append(
            f"High cyclomatic complexity: max {int(max_cc)} (threshold > {STRUCTURE_WARNING_THRESHOLDS['max_complexity']})."
        )
    if max_flen > STRUCTURE_WARNING_THRESHOLDS["max_func_len"]:
        warnings.append(
            f"Long function: max {int(max_flen)} lines (threshold > {STRUCTURE_WARNING_THRESHOLDS['max_func_len']})."
        )
    if max_nest > STRUCTURE_WARNING_THRESHOLDS["max_nesting"]:
        warnings.append(
            f"Deep nesting: max {int(max_nest)} levels (threshold > {STRUCTURE_WARNING_THRESHOLDS['max_nesting']})."
        )
    return warnings


def score_features(f: dict) -> dict:
    """Score a single file's feature dict.

    Returns a result dict with:
        score_percent      : float, 0–100
        grade              : str, A/B/C/D
        sub_scores         : dict of {metric: {"penalty": float, "reason": str|None}}
        reasons            : list[str]  plain-English issues
        reviewer_facts     : dict
        structure_warnings : list[str]  informational only (does not affect score)
    """
    score = 100.0
    sub_scores: dict[str, dict] = {}
    reasons: list[str] = []

    for metric_key, fn in _PENALTY_FNS:
        pen, reason = fn(f)
        pen = round(pen, 1)
        score -= pen
        sub_scores[metric_key] = {"penalty": pen, "reason": reason}
        if reason:
            reasons.append(reason)

    score_pct = round(max(0.0, score), 1)
    return {
        "score_percent": score_pct,
        "grade": grade(score_pct),
        "sub_scores": sub_scores,
        "reasons": reasons,
        "reviewer_facts": {k: round(float(f.get(k, 0.0)), 4) for k in REVIEWER_FACTS},
        "structure_warnings": compute_structure_warnings(f),
    }


# ---------------------------------------------------------------------------
# Norms model path
# ---------------------------------------------------------------------------
NORMS_PATH = Path(__file__).resolve().parent.parent / "models" / "norms.joblib"
MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "quality_model.joblib"


# ---------------------------------------------------------------------------
# QualityScorer — repo and file scoring with optional norms
# ---------------------------------------------------------------------------

class QualityScorer:
    """Score a repo or PR given a list of {path, content} dicts."""

    def __init__(
        self,
        model_path: Path = MODEL_PATH,
        norms_path: Path = NORMS_PATH,
    ):
        # Supervised quality model (Phase 2 labelling — optional)
        self._bundle = joblib.load(model_path) if Path(model_path).exists() else None
        # Norms model (Phase 2C — optional)
        self._norms = joblib.load(norms_path) if Path(norms_path).exists() else None

    @property
    def model_used(self) -> str:
        parts = []
        if self._norms:
            parts.append("rule_based+norms")
        else:
            parts.append("rule_based")
        if self._bundle:
            parts.append(f"({self._bundle['name']})")
        return "+".join(parts) if len(parts) > 1 else parts[0]

    # ------------------------------------------------------------------
    def _apply_norms(self, feats: dict, result: dict) -> dict:
        """Inject norm percentiles into reviewer_facts (does not change score)."""
        if not self._norms:
            return result
        try:
            ptype = feats.get("project_type", "general") or "general"
            norms_bundle = self._norms
            # Build feature vector for norms model
            ctx = {
                "project_type_enc": norms_bundle["type_enc"].get(ptype, norms_bundle["type_enc"].get("general", 0)),
                "n_repo_files": feats.get("n_repo_files", 1.0),
                "is_test_file": feats.get("is_test_file", 0.0),
                "is_init_file": feats.get("is_init_file", 0.0),
                "is_script": feats.get("is_script", 0.0),
                "folder_depth": feats.get("folder_depth", 0.0),
                "repo_total_loc_log": feats.get("repo_total_loc_log", 0.0),
            }
            x = [[ctx[k] for k in norms_bundle["norm_features"]]]
            norm_facts: dict[str, dict] = {}
            for target in ("loc", "comment_ratio"):
                mdl = norms_bundle["models"][target]
                p10, p50, p90 = [round(float(mdl[q].predict(x)[0]), 3) for q in ("p10", "p50", "p90")]
                norm_facts[f"{target}_norm"] = {"p10": p10, "p50": p50, "p90": p90}
            result["reviewer_facts"]["norms"] = norm_facts
        except Exception:
            pass
        return result

    # ------------------------------------------------------------------
    def score_file_features(self, feats: dict) -> dict:
        """Score a pre-computed feature dict (parse errors become unscored)."""
        if feats.get("parse_error", 0.0) or feats.get("syntax_errors", 0.0):
            return {
                "scored": False,
                "unscored_reason": "File has a syntax error and could not be parsed.",
                "reviewer_facts": {k: round(float(feats.get(k, 0.0)), 4) for k in REVIEWER_FACTS},
            }
        result = score_features(feats)
        result["scored"] = True
        return self._apply_norms(feats, result)

    # ------------------------------------------------------------------
    def _prepare_files(
        self,
        files: list[dict],
    ) -> tuple[list[dict], list[dict], list[dict]]:
        """Extract features and repo context.  Returns (rows, paths_meta, unscored)."""
        rows: list[dict] = []
        paths_meta: list[dict] = []
        unscored: list[dict] = []

        for fl in files:
            path = fl["path"]
            content = fl.get("content", "") or ""
            if not should_analyze(path, content):
                # Determine why we skipped
                from .features import is_generated_file, EXCLUDED_DIRS, MAX_FILE_BYTES, SUPPORTED_CODE_EXTENSIONS
                from pathlib import PurePosixPath
                p = PurePosixPath(path.replace("\\", "/"))
                if p.suffix.lower() not in SUPPORTED_CODE_EXTENSIONS:
                    reason = "not_code"
                elif any(part in EXCLUDED_DIRS for part in p.parts):
                    reason = "excluded_directory"
                elif is_generated_file(path, content):
                    reason = "generated_file"
                elif len(content.encode("utf-8", "ignore")) > MAX_FILE_BYTES:
                    reason = "file_too_large"
                elif not content.strip():
                    reason = "empty_file"
                else:
                    reason = "skipped"
                unscored.append({"path": path, "skipped": True, "reason": reason})
                continue
            feats = extract_file_features(content, rel_path=path)
            if feats.get("parse_error", 0.0):
                unscored.append({
                    "path": path,
                    "skipped": False,
                    "unscored": True,
                    "reason": "syntax_error",
                })
                continue
            rows.append(feats)
            paths_meta.append({"path": path})

        add_repo_context(rows)
        return rows, paths_meta, unscored

    def _resolve_project_type(self, files: list[dict], detected_type: str | None = None) -> dict:
        """Resolve detected project type and whether it fell back to 'general'."""
        from .project_type import detect_project_type_from_files, MIN_REPOS_FOR_TYPE

        if detected_type is None:
            det = detect_project_type_from_files(files)
            detected_type = det.get("project_type", "general") or "general"

        qualifying = set(self._norms.get("qualifying_types", [])) if self._norms else {"web"}
        if detected_type == "general":
            return {
                "project_type": "general",
                "detected_project_type": "general",
                "project_type_fallback": False,
                "project_type_fallback_reason": None,
            }
        if detected_type not in qualifying:
            return {
                "project_type": "general",
                "detected_project_type": detected_type,
                "project_type_fallback": True,
                "project_type_fallback_reason": (
                    f"'{detected_type}' has fewer than {MIN_REPOS_FOR_TYPE} reference repos; fell back to 'general'."
                ),
            }
        return {
            "project_type": detected_type,
            "detected_project_type": detected_type,
            "project_type_fallback": False,
            "project_type_fallback_reason": None,
        }

    # ------------------------------------------------------------------
    def score_repo(self, files: list[dict], detected_project_type: str | None = None) -> dict:
        """Score a repository.

        Args:
            files: list of {"path": str, "content": str}

        Returns:
            {
              "repo_score_percent": float | None,
              "grade": str | None,
              "model_used": str,
              "project_type": str,
              "detected_project_type": str,
              "project_type_fallback": bool,
              "project_type_fallback_reason": str | None,
              "files_analyzed": int,
              "files": [per-file results sorted worst-first],
              "files_unscored": [parse errors and skips],
              "summary": {...},
            }
        """
        ptype_info = self._resolve_project_type(files, detected_project_type)
        effective_ptype = ptype_info["project_type"]

        rows, paths_meta, unscored = self._prepare_files(files)

        results: list[dict] = []
        for pm, feats in zip(paths_meta, rows):
            feats["project_type"] = effective_ptype
            r = self.score_file_features(feats)
            r["path"] = pm["path"]
            r["language"] = feats.get("language", "python")
            r["loc"] = int(feats["loc"])
            r["sloc"] = int(feats["sloc"])
            r["five_metrics"] = {
                k: round(float(feats.get(k, 0.0)), 4)
                for k in ("loc", "comment_ratio", "duplicate_ratio", "style_per_100", "docstring_coverage")
            }
            results.append(r)

        if not results:
            return {
                "repo_score_percent": None,
                "grade": None,
                "model_used": self.model_used,
                **ptype_info,
                "files_analyzed": 0,
                "files": [],
                "files_unscored": unscored,
                "summary": {},
            }

        # Size-weighted mean (weight = sqrt(SLOC) so larger files matter more)
        scored = [r for r in results if r.get("scored", True)]
        if scored:
            weights = [math.sqrt(max(r["sloc"], 1)) for r in scored]
            repo_score = sum(r["score_percent"] * w for r, w in zip(scored, weights)) / sum(weights)
        else:
            repo_score = 0.0

        return {
            "repo_score_percent": round(repo_score, 1),
            "grade": grade(repo_score),
            "model_used": self.model_used,
            **ptype_info,
            "files_analyzed": len(results),
            "files": sorted(results, key=lambda r: r.get("score_percent", 101)),
            "files_unscored": unscored,
            "summary": {
                "total_loc": sum(r["loc"] for r in results),
                "avg_comment_ratio": round(
                    sum(r["five_metrics"]["comment_ratio"] for r in results) / len(results), 3
                ),
                "avg_style_per_100": round(
                    sum(r["five_metrics"]["style_per_100"] for r in results) / len(results), 2
                ),
                "files_needing_attention": [
                    {"path": r["path"], "score_percent": r.get("score_percent")}
                    for r in sorted(results, key=lambda r: r.get("score_percent", 101))[:5]
                    if r.get("score_percent", 101) < 70
                ],
            },
        }




