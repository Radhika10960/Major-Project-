"""Phase 2 tests: scoring design, PR endpoint, grades A-D only, unscored files."""
from __future__ import annotations
import pytest
from fastapi.testclient import TestClient
from app.features import extract_file_features, should_analyze, REVIEWER_FACTS, SCORED_METRICS
from app.scoring import score_features, grade, GRADE_THRESHOLDS, QualityScorer
from app.main import app

client = TestClient(app)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

GOOD_PY = '''\
"""A clean, well-documented module."""
import os


def clean_function(path: str) -> str:
    """Return the basename of path."""
    # strip trailing slash before splitting
    return os.path.basename(path.rstrip("/"))


def another_function(x: int, y: int) -> int:
    """Add two numbers."""
    # simple arithmetic
    return x + y
'''

BAD_PY = (
    "import os, sys, re\n"
    "def badName(x):\n"
    "  try:\n"
    "    if x:\n"
    "      for i in x:\n"
    "        if i:\n"
    "          while i:\n"
    "            i-=1\n"
    "  except:\n"
    "    pass\n"
) * 4   # repeated to trigger duplicate penalty too

SYNTAX_ERR_PY = "def (:"

LONG_PY = "\n".join(
    [f"x_{i} = {i}  # padding line" for i in range(600)]
)


# ---------------------------------------------------------------------------
# A) Scoring design
# ---------------------------------------------------------------------------

class TestScoringDesign:
    def test_grade_thresholds_config(self):
        """Grade thresholds are defined in one place and cover A/B/C/D only."""
        letters = [g for _, g in GRADE_THRESHOLDS]
        assert set(letters) == {"A", "B", "C", "D"}, "Only A/B/C/D grades allowed"
        assert "F" not in letters

    def test_no_f_grade(self):
        """grade() never returns F."""
        for score in [0, 1, 20, 49, 50, 69, 70, 84, 85, 100]:
            assert grade(float(score)) in {"A", "B", "C", "D"}
            assert grade(float(score)) != "F"

    def test_grade_boundaries(self):
        assert grade(100.0) == "A"
        assert grade(85.0) == "A"
        assert grade(84.9) == "B"
        assert grade(70.0) == "B"
        assert grade(69.9) == "C"
        assert grade(50.0) == "C"
        assert grade(49.9) == "D"
        assert grade(0.0) == "D"

    def test_reviewer_facts_do_not_change_score(self):
        """Mutating every reviewer fact to an extreme value must not change score_percent."""
        base_feats = extract_file_features(GOOD_PY, rel_path="app/module.py")
        base_result = score_features(base_feats)
        base_score = base_result["score_percent"]

        for key in REVIEWER_FACTS:
            mutated = dict(base_feats)
            mutated[key] = 9999.0  # extreme value
            result = score_features(mutated)
            assert result["score_percent"] == base_score, (
                f"Reviewer fact '{key}' changed the score from {base_score} to "
                f"{result['score_percent']} — it must NOT affect scoring."
            )

    def test_only_five_scored_metrics_in_sub_scores(self):
        """score_features() sub_scores contains exactly the 5 expected metric keys."""
        feats = extract_file_features(GOOD_PY)
        result = score_features(feats)
        expected_keys = {"file_length", "comment_ratio", "duplicate_ratio",
                         "style_violations", "docstring_coverage"}
        assert set(result["sub_scores"].keys()) == expected_keys

    def test_no_penalty_for_good_comment_ratio(self):
        """High comment ratio (above threshold) incurs zero penalty."""
        feats = extract_file_features(GOOD_PY)
        result = score_features(feats)
        assert result["sub_scores"]["comment_ratio"]["penalty"] == 0.0, (
            "Good comment ratio should not be penalised."
        )

    def test_no_penalty_for_full_docstring_coverage(self):
        """100% docstring coverage incurs zero penalty."""
        feats = extract_file_features(GOOD_PY)
        assert feats["docstring_coverage"] == 1.0
        result = score_features(feats)
        assert result["sub_scores"]["docstring_coverage"]["penalty"] == 0.0

    def test_score_percent_key_present(self):
        feats = extract_file_features(GOOD_PY)
        result = score_features(feats)
        assert "score_percent" in result
        assert 0.0 <= result["score_percent"] <= 100.0

    def test_syntax_error_returns_unscored_not_zero(self):
        """Parse errors produce an 'unscored' result, not score_percent=0."""
        scorer = QualityScorer()
        repo_result = scorer.score_repo([{"path": "bad.py", "content": SYNTAX_ERR_PY}])
        # Must appear in files_unscored, not in files
        assert repo_result["files_analyzed"] == 0
        assert len(repo_result["files_unscored"]) == 1
        assert repo_result["files_unscored"][0]["unscored"] is True

    def test_bad_code_scores_lower_than_good(self):
        scorer = QualityScorer()
        good_r = scorer.score_repo([{"path": "good.py", "content": GOOD_PY}])
        bad_r = scorer.score_repo([{"path": "bad.py", "content": BAD_PY}])
        good_score = good_r["repo_score_percent"]
        bad_score = bad_r["repo_score_percent"]
        assert good_score > bad_score, (
            f"Good code ({good_score}) should score higher than bad ({bad_score})."
        )

    def test_reviewer_facts_in_file_result(self):
        scorer = QualityScorer()
        result = scorer.score_repo([{"path": "good.py", "content": GOOD_PY}])
        f = result["files"][0]
        assert "reviewer_facts" in f
        for key in REVIEWER_FACTS:
            assert key in f["reviewer_facts"], f"Missing reviewer_fact: {key}"

    def test_five_metrics_in_file_result(self):
        scorer = QualityScorer()
        result = scorer.score_repo([{"path": "good.py", "content": GOOD_PY}])
        f = result["files"][0]
        assert "five_metrics" in f
        for key in ("loc", "comment_ratio", "duplicate_ratio", "style_per_100", "docstring_coverage"):
            assert key in f["five_metrics"]

    def test_long_file_penalised(self):
        """A 600-line padding file triggers the file_length penalty."""
        feats = extract_file_features(LONG_PY)
        result = score_features(feats)
        assert result["sub_scores"]["file_length"]["penalty"] > 0

    def test_api_response_uses_score_percent(self):
        r = client.post("/analyze", json={
            "repo_name": "demo",
            "files": [{"path": "good.py", "content": GOOD_PY}],
        })
        assert r.status_code == 200
        data = r.json()
        assert "repo_score_percent" in data
        assert "grade" in data
        assert data["grade"] in {"A", "B", "C", "D"}
        assert all(f["grade"] in {"A", "B", "C", "D"} for f in data["files"])

    def test_health(self):
        assert client.get("/health").json()["status"] == "ok"


# ---------------------------------------------------------------------------
# B) PR endpoint
# ---------------------------------------------------------------------------

class TestPREndpoint:
    def _pr_request(self, files, repo_context=None, repo_name="owner/repo", pr_number=42):
        payload = {
            "repo_name": repo_name,
            "pr_number": pr_number,
            "files": files,
        }
        if repo_context:
            payload["repo_context"] = repo_context
        return client.post("/analyze/pr", json=payload)

    def test_good_pr(self):
        """PR with clean Python files returns a valid score."""
        r = self._pr_request([
            {"path": "app/utils.py", "status": "added",
             "head_content": GOOD_PY, "additions": 20, "deletions": 0},
        ])
        assert r.status_code == 200
        data = r.json()
        assert data["pr_score_percent"] is not None
        assert data["grade"] in {"A", "B", "C", "D"}
        assert "pr_facts" in data
        assert data["pr_facts"]["py_files_changed"] == 1

    def test_bad_pr(self):
        """PR with messy Python files returns a low score."""
        r = self._pr_request([
            {"path": "app/mess.py", "status": "modified",
             "head_content": BAD_PY, "additions": 40, "deletions": 5},
        ])
        assert r.status_code == 200
        data = r.json()
        assert data["pr_score_percent"] is not None
        # bad code should not get A
        assert data["grade"] in {"B", "C", "D"}

    def test_pr_non_python_only(self):
        """PR with only non-Python files returns null score and all files skipped."""
        r = self._pr_request([
            {"path": "README.md", "status": "modified",
             "head_content": "# Hello", "additions": 1, "deletions": 0},
            {"path": "package.json", "status": "added",
             "head_content": "{}", "additions": 1, "deletions": 0},
        ])
        assert r.status_code == 200
        data = r.json()
        assert data["pr_score_percent"] is None
        assert data["grade"] is None
        assert len(data["files_skipped"]) == 2
        assert all(f["reason"] == "not_code" for f in data["files_skipped"])

    def test_pr_deleted_file_skipped(self):
        """Removed files are listed in files_skipped, not scored."""
        r = self._pr_request([
            {"path": "app/old.py", "status": "removed",
             "head_content": None, "additions": 0, "deletions": 50},
            {"path": "app/new.py", "status": "added",
             "head_content": GOOD_PY, "additions": 20, "deletions": 0},
        ])
        assert r.status_code == 200
        data = r.json()
        skipped_paths = [f["path"] for f in data["files_skipped"]]
        assert "app/old.py" in skipped_paths
        # new.py should be scored
        scored_paths = [f["path"] for f in data["files"]]
        assert "app/new.py" in scored_paths

    def test_pr_with_base_content_returns_delta(self):
        """When base_content is provided, response includes score_before/score_after/change."""
        r = self._pr_request([
            {
                "path": "app/module.py",
                "status": "modified",
                "head_content": GOOD_PY,
                "base_content": BAD_PY,
                "additions": 15,
                "deletions": 40,
            }
        ])
        assert r.status_code == 200
        data = r.json()
        assert data["files"], "Expected at least one scored file"
        f = data["files"][0]
        assert "score_before" in f
        assert "score_after" in f
        assert "change" in f
        # Good code (head) should score higher than bad code (base)
        assert f["score_after"] > f["score_before"], (
            f"score_after ({f['score_after']}) should exceed score_before ({f['score_before']})"
        )

    def test_pr_project_type_auto_detected(self):
        """project_type is detected from dependency_files when not supplied."""
        r = self._pr_request(
            files=[{"path": "app/api.py", "status": "added",
                    "head_content": GOOD_PY, "additions": 20, "deletions": 0}],
            repo_context={
                "n_repo_files": 10,
                "dependency_files": [
                    {"path": "requirements.txt", "content": "fastapi>=0.100\nuvicorn\n"}
                ],
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert data["pr_facts"]["detected_project_type"] == "web"

    def test_pr_facts_not_null(self):
        r = self._pr_request([
            {"path": "app/x.py", "status": "added",
             "head_content": GOOD_PY, "additions": 10, "deletions": 0},
        ])
        data = r.json()
        pf = data["pr_facts"]
        assert "files_changed" in pf
        assert "py_files_changed" in pf
        assert "additions" in pf
        assert "deletions" in pf
        assert pf["size_flag"] in {"small", "medium", "large"}
        assert "size_flag_thresholds" in pf

    def test_pr_no_f_grade(self):
        r = self._pr_request([
            {"path": "app/bad.py", "status": "added",
             "head_content": BAD_PY, "additions": 40, "deletions": 0},
        ])
        data = r.json()
        if data["grade"] is not None:
            assert data["grade"] in {"A", "B", "C", "D"}
            assert data["grade"] != "F"


class TestPhase4bCorrections:
    def test_style_penalty_monotonic(self):
        """Sweeping style_per_100 from 0 to 60 must be monotonically non-decreasing."""
        from app.scoring import _style_penalty
        prev_pen = 0.0
        for sph in range(0, 61):
            pen, _ = _style_penalty({"style_per_100": float(sph)})
            assert pen >= prev_pen, f"Non-monotonic style penalty at {sph}: {pen} < {prev_pen}"
            prev_pen = pen

    def test_structure_warnings_do_not_change_score(self):
        """Structure warnings fire on high complexity/func_len/nesting but never change score_percent."""
        base_feats = extract_file_features(GOOD_PY, rel_path="app/module.py")
        base_res = score_features(base_feats)
        assert base_res["structure_warnings"] == []

        mutated = dict(base_feats)
        mutated["max_complexity"] = 34.0
        mutated["max_func_len"] = 95.0
        mutated["max_nesting"] = 6.0
        mut_res = score_features(mutated)

        assert mut_res["score_percent"] == base_res["score_percent"]
        assert len(mut_res["structure_warnings"]) == 3

    def test_analyzed_plus_skipped_equals_total_files(self):
        """Number of analyzed + unscored/skipped files equals total input files."""
        scorer = QualityScorer()
        files = [
            {"path": "app/good.py", "content": GOOD_PY},
            {"path": "README.md", "content": "# Docs"},
            {"path": "requirements.txt", "content": "fastapi\n"},
            {"path": "app/bad_syntax.py", "content": SYNTAX_ERR_PY},
        ]
        res = scorer.score_repo(files)
        assert res["files_analyzed"] + len(res["files_unscored"]) == len(files)

    def test_project_type_and_fallback_in_repo_result(self):
        """Repo result includes project_type and fallback info."""
        scorer = QualityScorer()
        res = scorer.score_repo([
            {"path": "requirements.txt", "content": "torch\ntransformers\n"},
            {"path": "train.py", "content": "import torch\n" + GOOD_PY},
        ])
        assert res["detected_project_type"] == "data_ml"
        assert res["project_type"] == "general"
        assert res["project_type_fallback"] is True
        assert "15" in res["project_type_fallback_reason"]

    def test_multilanguage_scoring_js_java_go(self):
        """Non-Python source files (JS, Java, Go) are scored with the 5-metric engine."""
        scorer = QualityScorer()
        js_code = "// Clean helper\n/** Add two numbers */\nfunction add(a, b) {\n  return a + b;\n}\n"
        java_code = "// Main class\npublic class Main {\n  public static void main(String[] args) {\n    System.out.println(\"hi\");\n  }\n}\n"
        go_code = "package main\n// main entry\nfunc main() {\n\tprintln(\"hi\")\n}\n"
        res = scorer.score_repo([
            {"path": "src/app.js", "content": js_code},
            {"path": "src/Main.java", "content": java_code},
            {"path": "cmd/main.go", "content": go_code},
            {"path": "README.md", "content": "# Docs"},
        ])
        assert res["files_analyzed"] == 3
        assert len(res["files_unscored"]) == 1
        assert res["repo_score_percent"] is not None
        langs = {f["language"] for f in res["files"]}
        assert langs == {"javascript", "java", "go"}
