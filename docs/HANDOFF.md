# Code Quality Service — Integration & Handoff Guide

This service provides Python code-quality analysis for whole repositories (`POST /analyze`) and pull requests (`POST /analyze/pr`).

---

## 1. Quick Start & Execution

### Local Development
```bash
# Activate virtual environment
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run pytest suite
python -m pytest tests/ -v

# Run FastAPI dev server (port 8000)
uvicorn app.main:app --reload --port 8000
```
Interactive Swagger docs: [http://localhost:8000/docs](http://localhost:8000/docs)

### Environment Variables
| Variable | Required | Description |
|---|---|---|
| `QUALITY_API_KEY` | Optional | Shared secret token expected in the `x-api-key` header of incoming requests. If unset, auth is bypassed. |
| `GITHUB_TOKEN` | Optional | GitHub personal access token used by data collection scripts (`scripts/collect_repos.py`). |

### Docker Deployment
```bash
# Build Docker image
docker build -t code-quality-service .

# Run container with API key
docker run -p 8000:8000 -e QUALITY_API_KEY=your_secret_token code-quality-service
```

---

## 2. API Contract for JS Backend

Both endpoints use the same underlying 5-metric scoring engine. Scores are returned as `score_percent` (0.0 to 100.0, one decimal). Grades are `A`, `B`, `C`, `D` only (no `F`).

### A) POST /analyze (Full Repository)
Use this to score an entire repository.

#### Request Body
```json
{
  "repo_name": "owner/repo",
  "files": [
    {
      "path": "app/main.py",
      "content": "from fastapi import FastAPI\napp = FastAPI()\n"
    },
    {
      "path": "app/utils.py",
      "content": "\"\"\"Utility functions.\"\"\"\ndef add(a: int, b: int) -> int:\n    \"\"\"Add two integers.\"\"\"\n    # simple sum\n    return a + b\n"
    }
  ]
}
```

#### Response (200 OK)
```json
{
  "repo_name": "owner/repo",
  "repo_score_percent": 95.0,
  "grade": "A",
  "model_used": "rule_based+norms",
  "files_analyzed": 2,
  "files": [
    {
      "path": "app/main.py",
      "loc": 2,
      "sloc": 2,
      "score_percent": 90.0,
      "grade": "A",
      "scored": true,
      "sub_scores": {
        "file_length": {"penalty": 0.0, "reason": null},
        "comment_ratio": {"penalty": 0.0, "reason": null},
        "duplicate_ratio": {"penalty": 0.0, "reason": null},
        "style_violations": {"penalty": 0.0, "reason": null},
        "docstring_coverage": {"penalty": 10.0, "reason": "Only 0% of functions/classes have docstrings (aim for 50%+)."}
      },
      "reasons": ["Only 0% of functions/classes have docstrings (aim for 50%+)."],
      "five_metrics": {
        "loc": 2.0,
        "comment_ratio": 0.0,
        "duplicate_ratio": 0.0,
        "style_per_100": 0.0,
        "docstring_coverage": 0.0
      },
      "reviewer_facts": {
        "n_functions": 0.0,
        "n_classes": 0.0,
        "avg_func_len": 0.0,
        "max_func_len": 0.0,
        "avg_complexity": 0.0,
        "max_complexity": 0.0,
        "max_nesting": 0.0,
        "maintainability_index": 100.0,
        "unused_imports": 0.0,
        "todo_count": 0.0,
        "bare_excepts": 0.0,
        "syntax_errors": 0.0,
        "norms": {
          "loc_norm": {"p10": 11.0, "p50": 72.0, "p90": 514.4},
          "comment_ratio_norm": {"p10": 0.0, "p50": 0.024, "p90": 0.189}
        }
      }
    }
  ],
  "files_unscored": [],
  "summary": {
    "total_loc": 9,
    "avg_comment_ratio": 0.125,
    "avg_style_per_100": 0.0,
    "files_needing_attention": []
  }
}
```

---

### B) POST /analyze/pr (Pull Request Scoring)
Use this to evaluate pull requests.

#### PR Size Thresholds (Chosen by Us)
- **`small`**: Total line changes (additions + deletions) $\le 200$.
- **`medium`**: Total line changes between $201$ and $1,000$.
- **`large`**: Total line changes $> 1,000$.

#### Filtering & Handling Logic
1. **Scored Files**: Only `added`, `modified`, and `renamed` `.py` files are scored.
2. **Skipped Files**:
   - `removed` files -> skipped with `"reason": "removed"`.
   - Non-Python files (`.md`, `.json`, etc.) -> skipped with `"reason": "not_python"`.
   - Excluded directories (`node_modules/`, `venv/`, etc.) -> skipped with `"reason": "excluded_directory"`.
   - Generated files (e.g. `*_pb2.py`, `# auto-generated`) -> skipped with `"reason": "generated_file"`.
   - Empty files or files >1MB -> skipped with `"reason": "empty_file"` or `"reason": "file_too_large"`.
3. **Parse Errors**: Unparseable files are recorded with `"reason": "syntax_error"` and marked `"unscored"`.
4. **Before vs. After Delta**: When `base_content` is provided for a file, the response includes `score_before`, `score_after`, and `change` ($+ \text{or} - \text{delta}$).

#### Sample Request from JS Backend
```json
{
  "repo_name": "owner/repo",
  "pr_number": 104,
  "repo_context": {
    "n_repo_files": 45,
    "dependency_files": [
      {
        "path": "requirements.txt",
        "content": "fastapi>=0.110\nuvicorn>=0.29\n"
      }
    ]
  },
  "files": [
    {
      "path": "app/auth.py",
      "status": "modified",
      "head_content": "\"\"\"Auth module.\"\"\"\ndef verify_token(tok: str) -> bool:\n    \"\"\"Validate token.\"\"\"\n    # auth check\n    return bool(tok)\n",
      "base_content": "def verify_token(tok):\n  return bool(tok)\n",
      "additions": 6,
      "deletions": 2
    },
    {
      "path": "legacy_cleanup.py",
      "status": "removed",
      "head_content": null,
      "additions": 0,
      "deletions": 55
    },
    {
      "path": "README.md",
      "status": "modified",
      "head_content": "# Updated Docs",
      "additions": 1,
      "deletions": 0
    }
  ]
}
```

#### Sample Response (200 OK)
```json
{
  "repo_name": "owner/repo",
  "pr_number": 104,
  "pr_score_percent": 100.0,
  "grade": "A",
  "model_used": "rule_based+norms",
  "files": [
    {
      "path": "app/auth.py",
      "loc": 6,
      "sloc": 6,
      "score_percent": 100.0,
      "grade": "A",
      "scored": true,
      "score_before": 80.0,
      "score_after": 100.0,
      "change": 20.0,
      "sub_scores": {
        "file_length": {"penalty": 0.0, "reason": null},
        "comment_ratio": {"penalty": 0.0, "reason": null},
        "duplicate_ratio": {"penalty": 0.0, "reason": null},
        "style_violations": {"penalty": 0.0, "reason": null},
        "docstring_coverage": {"penalty": 0.0, "reason": null}
      },
      "reasons": [],
      "five_metrics": {
        "loc": 6.0,
        "comment_ratio": 0.167,
        "duplicate_ratio": 0.0,
        "style_per_100": 0.0,
        "docstring_coverage": 1.0
      },
      "reviewer_facts": {
        "n_functions": 1.0,
        "n_classes": 0.0,
        "avg_func_len": 4.0,
        "max_func_len": 4.0,
        "avg_complexity": 1.0,
        "max_complexity": 1.0,
        "max_nesting": 0.0,
        "maintainability_index": 100.0,
        "unused_imports": 0.0,
        "todo_count": 0.0,
        "bare_excepts": 0.0,
        "syntax_errors": 0.0
      }
    }
  ],
  "files_skipped": [
    {
      "path": "legacy_cleanup.py",
      "reason": "removed"
    },
    {
      "path": "README.md",
      "reason": "not_python"
    }
  ],
  "pr_facts": {
    "files_changed": 3,
    "py_files_changed": 1,
    "additions": 7,
    "deletions": 57,
    "size_flag": "small",
    "size_flag_thresholds": {
      "small": "<= 200 total line changes",
      "medium": "201–1000 total line changes",
      "large": "> 1000 total line changes"
    },
    "detected_project_type": "web"
  }
}
```

---

## 3. Error Handling & Edge Cases

| Scenario | HTTP Status | Response Details |
|---|---|---|
| Invalid or Missing API Key (when `QUALITY_API_KEY` set) | `401 Unauthorized` | `{"detail": "Invalid API key"}` |
| No scoreable Python files in PR (e.g. docs-only PR) | `200 OK` | `pr_score_percent: null`, `grade: null`, all files listed in `files_skipped` |
| Syntax error in a submitted Python file | `200 OK` | File is marked `"unscored": true`, `score_percent` is omitted, and listed in `files_unscored` or `files_skipped` with `reason: "syntax_error"` |
| Request payload has no files or >500 files | `422 Unprocessable Entity` | Pydantic validation error (`min_length=1, max_length=500`) |
