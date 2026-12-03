# Python Code Quality Service — Backend Integration Guide

This guide is for backend engineers integrating the Python Code Quality Service (`services/code-quality/`) into a Node.js / JavaScript application.

---

## 1. Architecture Overview

The Python Code Quality Service is a stateless HTTP microservice built with FastAPI. It performs measurement and scoring across Python repositories and pull requests using:
- **5 Scored Metrics**: File length (`loc`/`sloc`), comment ratio (`comment_ratio`), duplicate code ratio (`duplicate_ratio`), formatting style violations (`style_per_100`), and docstring coverage (`docstring_coverage`).
- **Reviewer Facts**: Additional signals (cyclomatic complexity, nesting depth, maintainability index, unused imports, bare excepts) provided as informational context without altering the numeric score.
- **Grades**: Standard academic scale `A` (85–100%), `B` (70–84.9%), `C` (50–69.9%), and `D` (<50%). There is **no F grade**.
- **Unscored Files**: Files that fail syntax parsing are marked `"unscored"` rather than penalised to 0%.

---

## 2. Environment Variables

| Variable | Type | Default | Description |
|---|---|---|---|
| `PYTHON_SERVICE_URL` | String | `http://localhost:8000` | Base URL of the Python service. |
| `QUALITY_API_KEY` | String | *empty* | Optional shared secret token. If configured on the Python service, incoming requests must include it in the `x-api-key` header. |

---

## 3. Endpoints & Request Contracts

### A) Repository Analysis: `POST /analyze`

#### Request Payload
```json
{
  "repo_name": "owner/repository-name",
  "files": [
    {
      "path": "app/main.py",
      "content": "from fastapi import FastAPI\napp = FastAPI()\n"
    },
    {
      "path": "app/utils.py",
      "content": "\"\"\"Helper functions.\"\"\"\ndef add(a: int, b: int) -> int:\n    \"\"\"Add two numbers.\"\"\"\n    # compute sum\n    return a + b\n"
    }
  ]
}
```

#### Pre-Filtering Rules (Recommended in Node.js Backend)
Before sending files to `POST /analyze`:
1. **File Extension**: Only send `.py` files.
2. **Excluded Folders**: Skip virtual environments and third-party vendor directories:
   `venv`, `.venv`, `env`, `node_modules`, `migrations`, `__pycache__`, `site-packages`, `build`, `dist`, `.git`, `.tox`, `vendor`, `third_party`.
3. **Generated Files**: Skip protobuf/codegen files matching `_pb2.py`, `_pb2_grpc.py`, or files with `@generated` / `auto-generated` in the first 60 lines.
4. **Size Cap**: Skip files exceeding 1 MB (`1,000,000` bytes) or completely empty files.
5. **Batch Cap**: The endpoint accepts between 1 and 500 files per request.

#### Real Response Example
```json
{
  "repo_name": "bottlepy/bottle",
  "repo_score_percent": 71.0,
  "grade": "B",
  "model_used": "rule_based+norms",
  "files_analyzed": 30,
  "files": [
    {
      "path": "test/test_multipart.py",
      "loc": 687,
      "sloc": 643,
      "score_percent": 51.5,
      "grade": "C",
      "scored": true,
      "sub_scores": {
        "file_length": {
          "penalty": 4.7,
          "reason": "File is 687 lines long; consider splitting it into smaller modules."
        },
        "comment_ratio": {
          "penalty": 20.0,
          "reason": "Only 0.3% of lines are comments — almost none. Aim for at least 5% for readability."
        },
        "duplicate_ratio": {
          "penalty": 9.0,
          "reason": "18% of code is duplicated."
        },
        "style_violations": {
          "penalty": 4.9,
          "reason": "6.1 PEP8 formatting violations per 100 lines."
        },
        "docstring_coverage": {
          "penalty": 10.0,
          "reason": "Only 0% of functions/classes have docstrings (aim for 50%+)."
        }
      },
      "reasons": [
        "File is 687 lines long; consider splitting it into smaller modules.",
        "Only 0.3% of lines are comments — almost none. Aim for at least 5% for readability.",
        "18% of code is duplicated.",
        "6.1 PEP8 formatting violations per 100 lines.",
        "Only 0% of functions/classes have docstrings (aim for 50%+)."
      ],
      "five_metrics": {
        "loc": 687.0,
        "comment_ratio": 0.0031,
        "duplicate_ratio": 0.18,
        "style_per_100": 6.11,
        "docstring_coverage": 0.0
      },
      "reviewer_facts": {
        "n_functions": 18.0,
        "n_classes": 3.0,
        "avg_func_len": 28.4,
        "max_func_len": 94.0,
        "avg_complexity": 3.8,
        "max_complexity": 11.0,
        "max_nesting": 3.0,
        "maintainability_index": 52.4,
        "unused_imports": 0.0,
        "todo_count": 0.0,
        "bare_excepts": 0.0,
        "syntax_errors": 0.0,
        "norms": {
          "loc_norm": { "p10": 9.0, "p50": 68.0, "p90": 475.2 },
          "comment_ratio_norm": { "p10": 0.0, "p50": 0.029, "p90": 0.203 }
        }
      }
    }
  ],
  "files_unscored": [],
  "summary": {
    "total_loc": 9242,
    "avg_comment_ratio": 0.038,
    "avg_style_per_100": 6.68,
    "files_needing_attention": [
      { "path": "test/test_multipart.py", "score_percent": 51.5 },
      { "path": "test/test_stpl.py", "score_percent": 57.9 },
      { "path": "test/test_mount.py", "score_percent": 59.7 },
      { "path": "test/tools.py", "score_percent": 60.1 },
      { "path": "test/test_router.py", "score_percent": 62.4 }
    ]
  }
}
```

---

### B) Pull Request Analysis: `POST /analyze/pr`

#### Request Payload
```json
{
  "repo_name": "bottlepy/bottle",
  "pr_number": 1449,
  "repo_context": {
    "n_repo_files": 2,
    "dependency_files": [
      {
        "path": "setup.py",
        "content": "from setuptools import setup\nsetup(name='bottle')\n"
      }
    ]
  },
  "files": [
    {
      "path": "bottle.py",
      "status": "modified",
      "head_content": "# [File content at PR head SHA] ...",
      "base_content": "# [File content at PR base SHA] ...",
      "additions": 10,
      "deletions": 5
    },
    {
      "path": "test/test_sendfile.py",
      "status": "modified",
      "head_content": "# [File content at PR head SHA] ...",
      "base_content": "# [File content at PR base SHA] ...",
      "additions": 18,
      "deletions": 12
    },
    {
      "path": "docs/changelog.rst",
      "status": "modified",
      "head_content": null,
      "base_content": null,
      "additions": 5,
      "deletions": 0
    }
  ]
}
```

#### Real Response Example
```json
{
  "repo_name": "bottlepy/bottle",
  "pr_number": 1449,
  "pr_score_percent": 70.1,
  "grade": "B",
  "model_used": "rule_based+norms",
  "files": [
    {
      "path": "bottle.py",
      "loc": 4675,
      "sloc": 3688,
      "score_percent": 69.5,
      "grade": "C",
      "scored": true,
      "score_before": 69.5,
      "score_after": 69.5,
      "change": 0.0,
      "sub_scores": {
        "file_length": { "penalty": 25.0, "reason": "File is 4675 lines long; consider splitting it into smaller modules." },
        "comment_ratio": { "penalty": 0.0, "reason": null },
        "duplicate_ratio": { "penalty": 0.0, "reason": null },
        "style_violations": { "penalty": 0.0, "reason": null },
        "docstring_coverage": { "penalty": 5.5, "reason": "Only 45% of functions/classes have docstrings (aim for 50%+)." }
      },
      "reasons": [
        "File is 4675 lines long; consider splitting it into smaller modules.",
        "Only 45% of functions/classes have docstrings (aim for 50%+)."
      ],
      "five_metrics": {
        "loc": 4675.0,
        "comment_ratio": 0.064,
        "duplicate_ratio": 0.04,
        "style_per_100": 1.2,
        "docstring_coverage": 0.45
      },
      "reviewer_facts": {
        "n_functions": 124.0,
        "n_classes": 28.0,
        "avg_func_len": 18.2,
        "max_func_len": 110.0,
        "avg_complexity": 4.1,
        "max_complexity": 22.0,
        "max_nesting": 4.0,
        "maintainability_index": 48.2,
        "unused_imports": 2.0,
        "todo_count": 1.0,
        "bare_excepts": 0.0,
        "syntax_errors": 0.0
      }
    },
    {
      "path": "test/test_sendfile.py",
      "loc": 169,
      "sloc": 141,
      "score_percent": 72.9,
      "grade": "B",
      "scored": true,
      "score_before": 71.2,
      "score_after": 72.9,
      "change": 1.7,
      "sub_scores": {
        "file_length": { "penalty": 0.0, "reason": null },
        "comment_ratio": { "penalty": 12.0, "reason": "Only 3.5% of lines are comments (healthy range is 5–25%)." },
        "duplicate_ratio": { "penalty": 0.0, "reason": null },
        "style_violations": { "penalty": 5.1, "reason": "5.1 PEP8 formatting violations per 100 lines." },
        "docstring_coverage": { "penalty": 10.0, "reason": "Only 0% of functions/classes have docstrings (aim for 50%+)." }
      },
      "reasons": [
        "Only 3.5% of lines are comments (healthy range is 5–25%).",
        "5.1 PEP8 formatting violations per 100 lines.",
        "Only 0% of functions/classes have docstrings (aim for 50%+)."
      ],
      "five_metrics": {
        "loc": 169.0,
        "comment_ratio": 0.035,
        "duplicate_ratio": 0.0,
        "style_per_100": 5.1,
        "docstring_coverage": 0.0
      },
      "reviewer_facts": {
        "n_functions": 6.0,
        "n_classes": 1.0,
        "avg_func_len": 14.0,
        "max_func_len": 35.0,
        "avg_complexity": 2.0,
        "max_complexity": 4.0,
        "max_nesting": 2.0,
        "maintainability_index": 68.0,
        "unused_imports": 0.0,
        "todo_count": 0.0,
        "bare_excepts": 0.0,
        "syntax_errors": 0.0
      }
    }
  ],
  "files_skipped": [
    {
      "path": "docs/changelog.rst",
      "reason": "not_python"
    }
  ],
  "pr_facts": {
    "files_changed": 3,
    "py_files_changed": 2,
    "additions": 28,
    "deletions": 17,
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

## 4. Reusable Node.js Pattern

Here is a clean pattern for calling the Python service from Node.js (Node 18+ with native `fetch`):

```javascript
async function analyzePythonRepo(repoName, files, apiKey = process.env.QUALITY_API_KEY) {
  const serviceUrl = process.env.PYTHON_SERVICE_URL || 'http://localhost:8000';
  const headers = { 'Content-Type': 'application/json' };
  if (apiKey) {
    headers['x-api-key'] = apiKey;
  }

  const response = await fetch(`${serviceUrl}/analyze`, {
    method: 'POST',
    headers,
    body: JSON.stringify({
      repo_name: repoName,
      files // Array of { path: string, content: string }
    })
  });

  if (!response.ok) {
    const errorText = await response.text();
    throw new Error(`Python Code Quality Service failed (${response.status}): ${errorText}`);
  }

  return response.json();
}
```

---

## 5. Rate Limiting & Error Cases

| Error Scenario | Service Behavior | Node.js Backend Action |
|---|---|---|
| **Invalid API Key** | `401 Unauthorized` with `{"detail": "Invalid API key"}` | Verify `QUALITY_API_KEY` configuration. |
| **Payload Too Large** | `422 Unprocessable Entity` if files > 500 | Batch requests or cap at 300 files per repo. |
| **No Python Files in PR** | `200 OK` with `pr_score_percent: null`, `grade: null` | Safely handle `null` in UI (display "No Python files to score"). |
| **Syntax Error in File** | `200 OK` with file marked `scored: false`, `reason: "syntax_error"` | Show parse warning for that file without failing the whole repo request. |
| **GitHub Rate Limits** | Upstream GitHub API returns `403` / `429` | Backend should configure a `GITHUB_TOKEN` to raise API quotas from 60 to 5,000 req/hr. |
