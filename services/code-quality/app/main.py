"""FastAPI service — Code Quality API.

Endpoints:
  GET  /health
  POST /analyze        (repo scoring)
  POST /analyze/pr     (PR scoring — same scoring function, one code path)
"""
from __future__ import annotations

import os
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .features import EXCLUDED_DIRS, MAX_FILE_BYTES, SUPPORTED_CODE_EXTENSIONS, is_generated_file, should_analyze
from .project_type import detect_project_type_from_files
from .scoring import QualityScorer, grade

app = FastAPI(
    title="Code Quality Service",
    version="2.0.0",
    description=(
        "ML-assisted Python code-quality scoring. "
        "POST /analyze for repos, POST /analyze/pr for pull requests."
    ),
)
scorer = QualityScorer()
API_KEY = os.getenv("QUALITY_API_KEY")  # optional shared secret with JS backend


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def check_key(x_api_key: str | None = Header(default=None)):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


# ---------------------------------------------------------------------------
# Shared schemas
# ---------------------------------------------------------------------------
class FileIn(BaseModel):
    path: str
    content: str


# ---------------------------------------------------------------------------
# /analyze  (repo)
# ---------------------------------------------------------------------------
class AnalyzeRequest(BaseModel):
    repo_name: str | None = None
    files: list[FileIn] = Field(min_length=1, max_length=500)


@app.get("/health")
def health():
    return {"status": "ok", "model_used": scorer.model_used}


@app.post("/analyze", dependencies=[Depends(check_key)])
def analyze(req: AnalyzeRequest):
    """Score a full repository.

    Request:
        repo_name  : optional string label
        files      : up to 500 {path, content} dicts

    Response:
        repo_score_percent : float 0-100 (size-weighted mean of scored files)
        grade              : A/B/C/D
        model_used         : str
        files_analyzed     : int (scored files only)
        files              : list sorted worst-first; each has score_percent, grade,
                             sub_scores, reasons, reviewer_facts, five_metrics
        files_unscored     : files skipped (not Python, generated, etc.) or with
                             syntax errors — not counted in repo_score_percent
        summary            : aggregate stats
    """
    result = scorer.score_repo([f.model_dump() for f in req.files])
    result["repo_name"] = req.repo_name
    return result


# ---------------------------------------------------------------------------
# /analyze/pr  (pull request) — same scorer, different request shape
# ---------------------------------------------------------------------------
class PRRepoContext(BaseModel):
    """Context about the target repository.  project_type is optional — if
    omitted it is auto-detected from dependency_files."""
    project_type: str | None = None
    n_repo_files: int = 1
    dependency_files: list[FileIn] = Field(default_factory=list)


class PRFileIn(BaseModel):
    path: str
    status: Literal["added", "modified", "renamed", "removed"]
    head_content: str | None = None      # content of the file in the PR branch
    base_content: str | None = None      # content before the change (optional)
    additions: int = 0
    deletions: int = 0


class PRAnalyzeRequest(BaseModel):
    repo_name: str | None = None
    pr_number: int | None = None
    repo_context: PRRepoContext = Field(default_factory=PRRepoContext)
    files: list[PRFileIn] = Field(min_length=1, max_length=500)


# PR size thresholds (chosen by us — documented in docs/HANDOFF.md)
_PR_SIZE_SMALL = 200    # total additions+deletions
_PR_SIZE_LARGE = 1000


def _pr_size_flag(total_changes: int) -> str:
    if total_changes <= _PR_SIZE_SMALL:
        return "small"
    if total_changes <= _PR_SIZE_LARGE:
        return "medium"
    return "large"


@app.post("/analyze/pr", dependencies=[Depends(check_key)])
def analyze_pr(req: PRAnalyzeRequest):
    """Score a pull request.

    Scores only added/modified/renamed .py files that pass the skip filter.
    Uses the SAME scoring function as /analyze (no duplicated logic).

    Request:
        repo_name     : optional label
        pr_number     : optional int
        repo_context  : {project_type?, n_repo_files, dependency_files[]}
        files         : [{path, status, head_content?, base_content?,
                          additions, deletions}]

    Response:
        pr_score_percent  : float 0-100 or null (if no scoreable files)
        grade             : A/B/C/D or null
        model_used        : str
        files             : per-file results (each with score_percent, grade,
                            sub_scores, reasons, reviewer_facts, five_metrics;
                            plus score_before/score_after/change when base given)
        files_skipped     : [{path, reason}] for every skipped file
        pr_facts          : reviewer-only aggregate facts (do not change score)
    """
    # 1. Resolve project type
    ctx = req.repo_context
    project_type = ctx.project_type
    if not project_type:
        dep_files = [{"path": f.path, "content": f.content} for f in ctx.dependency_files]
        detected = detect_project_type_from_files(dep_files)
        project_type = detected.get("project_type", "general") or "general"

    # 2. Categorise PR files
    files_skipped: list[dict] = []
    to_score: list[dict] = []          # {path, head_content, base_content}

    total_additions = 0
    total_deletions = 0
    py_files_changed = 0
    files_changed = len(req.files)

    for pf in req.files:
        total_additions += pf.additions
        total_deletions += pf.deletions

        # Skip removed files
        if pf.status == "removed":
            files_skipped.append({"path": pf.path, "reason": "removed"})
            continue

        # Skip non-code files
        from pathlib import PurePosixPath
        if PurePosixPath(pf.path.replace("\\", "/")).suffix.lower() not in SUPPORTED_CODE_EXTENSIONS:
            files_skipped.append({"path": pf.path, "reason": "not_code"})
            continue

        content = pf.head_content or ""

        # Skip generated/vendored/excluded
        if not should_analyze(pf.path, content):
            from .features import EXCLUDED_DIRS as _EXC
            p = PurePosixPath(pf.path.replace("\\", "/"))
            if any(part in _EXC for part in p.parts):
                reason = "excluded_directory"
            elif is_generated_file(pf.path, content):
                reason = "generated_file"
            elif len(content.encode("utf-8", "ignore")) > MAX_FILE_BYTES:
                reason = "file_too_large"
            elif not content.strip():
                reason = "empty_file"
            else:
                reason = "skipped"
            files_skipped.append({"path": pf.path, "reason": reason})
            continue

        py_files_changed += 1
        to_score.append({
            "path": pf.path,
            "content": content,
            "base_content": pf.base_content,
        })

    # 3. Score head files via the shared scorer (one code path)
    head_files = [{"path": f["path"], "content": f["content"]} for f in to_score]
    head_result = scorer.score_repo(head_files, detected_project_type=project_type)

    # Map path -> result
    head_by_path = {r["path"]: r for r in head_result["files"]}
    # Also capture unscored from head
    for u in head_result.get("files_unscored", []):
        if u.get("skipped"):
            files_skipped.append({"path": u["path"], "reason": u.get("reason", "skipped")})
        else:
            files_skipped.append({"path": u["path"], "reason": "syntax_error"})

    # 4. For files with base_content, score base and attach delta
    file_results: list[dict] = []
    for entry in to_score:
        path = entry["path"]
        r = dict(head_by_path.get(path, {"path": path, "unscored": True}))
        r["path"] = path

        base_content = entry.get("base_content")
        if base_content and r.get("scored", True) and not r.get("unscored"):
            base_files = [{"path": path, "content": base_content}]
            base_result = scorer.score_repo(base_files)
            base_scored = base_result["files"][0] if base_result["files"] else None
            if base_scored:
                r["score_before"] = base_scored.get("score_percent")
                r["score_after"] = r.get("score_percent")
                if r["score_before"] is not None and r["score_after"] is not None:
                    r["change"] = round(r["score_after"] - r["score_before"], 1)

        file_results.append(r)

    # 5. Aggregate PR score (same weighted mean as repo)
    import math
    scored_files = [r for r in file_results if r.get("scored", False)]
    if scored_files:
        weights = [math.sqrt(max(r.get("sloc", 1), 1)) for r in scored_files]
        pr_score = sum(r["score_percent"] * w for r, w in zip(scored_files, weights)) / sum(weights)
        pr_score_pct = round(pr_score, 1)
        pr_grade = grade(pr_score_pct)
    else:
        pr_score_pct = None
        pr_grade = None

    # 6. pr_facts — reviewer only, do not affect score
    total_changes = total_additions + total_deletions
    pr_facts = {
        "files_changed": files_changed,
        "py_files_changed": py_files_changed,
        "additions": total_additions,
        "deletions": total_deletions,
        "size_flag": _pr_size_flag(total_changes),
        "size_flag_thresholds": {
            "small": f"<= {_PR_SIZE_SMALL} total line changes",
            "medium": f"{_PR_SIZE_SMALL + 1}–{_PR_SIZE_LARGE} total line changes",
            "large": f"> {_PR_SIZE_LARGE} total line changes",
        },
        "detected_project_type": project_type,
    }

    return {
        "repo_name": req.repo_name,
        "pr_number": req.pr_number,
        "pr_score_percent": pr_score_pct,
        "grade": pr_grade,
        "model_used": scorer.model_used,
        "project_type": head_result.get("project_type", "general"),
        "detected_project_type": head_result.get("detected_project_type", project_type),
        "project_type_fallback": head_result.get("project_type_fallback", False),
        "project_type_fallback_reason": head_result.get("project_type_fallback_reason"),
        "files": sorted(file_results, key=lambda r: r.get("score_percent", 101)),
        "files_skipped": files_skipped,
        "pr_facts": pr_facts,
    }
