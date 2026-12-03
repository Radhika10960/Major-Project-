"""Unit tests for Phase 1: feature extraction refactoring and rule-based project type detection."""
import pytest
from app.features import (
    SCORED_METRICS,
    REVIEWER_FACTS,
    CONTEXT_FEATURES,
    extract_file_features,
    get_scored_metrics,
    get_reviewer_facts,
    get_context_features,
    add_repo_context,
    is_test_file,
    is_init_file,
    is_script,
    folder_depth,
)
from app.project_type import (
    detect_project_type_from_files,
    resolve_effective_type,
    PROJECT_TYPES,
)


def test_feature_sets_defined():
    # Exactly 5 logical scored metrics: file length (loc/sloc), comment ratio, duplicate ratio, style violations, docstring coverage
    assert "loc" in SCORED_METRICS
    assert "sloc" in SCORED_METRICS
    assert "comment_ratio" in SCORED_METRICS
    assert "duplicate_ratio" in SCORED_METRICS
    assert "style_per_100" in SCORED_METRICS
    assert "docstring_coverage" in SCORED_METRICS

    # Reviewer facts must be separated and not overlap with scored metrics
    for rf in REVIEWER_FACTS:
        assert rf not in SCORED_METRICS

    assert "syntax_errors" in REVIEWER_FACTS
    assert "unused_imports" in REVIEWER_FACTS
    assert "avg_complexity" in REVIEWER_FACTS
    assert "maintainability_index" in REVIEWER_FACTS


def test_context_features_detection():
    # Test file detection
    assert is_test_file("tests/test_foo.py") == 1.0
    assert is_test_file("app/foo_test.py") == 1.0
    assert is_test_file("app/service.py") == 0.0

    # Init file detection
    assert is_init_file("app/__init__.py") == 1.0
    assert is_init_file("app/main.py") == 0.0

    # Script detection
    script_code = 'print("hello")\nif __name__ == "__main__":\n    main()\n'
    module_code = 'def foo():\n    return 42\n'
    assert is_script(script_code) == 1.0
    assert is_script(module_code) == 0.0

    # Depth detection
    assert folder_depth("main.py") == 0.0
    assert folder_depth("app/main.py") == 1.0
    assert folder_depth("services/code_quality/app/main.py") == 3.0


def test_extract_file_features_structure():
    code = '''"""Sample module docstring."""
import os

def helper(x: int) -> int:
    """Helper function."""
    # comment here
    return x * 2

if __name__ == "__main__":
    helper(10)
'''
    feats = extract_file_features(code, rel_path="tests/test_sample.py")
    assert feats["docstring_coverage"] == 1.0
    assert feats["comment_ratio"] > 0.0
    assert feats["is_test_file"] == 1.0
    assert feats["is_script"] == 1.0
    assert feats["folder_depth"] == 1.0
    assert feats["syntax_errors"] == 0.0
    assert feats["parse_error"] == 0.0

    scored = feats["scored_metrics"]
    reviewer = feats["reviewer_facts"]
    ctx = feats["context"]

    assert isinstance(scored, dict)
    assert isinstance(reviewer, dict)
    assert isinstance(ctx, dict)
    assert "comment_ratio" in scored
    assert "avg_complexity" in reviewer
    assert "is_test_file" in ctx


def test_add_repo_context():
    rows = [
        {"loc": 100.0, "sloc": 80.0, "context": {}},
        {"loc": 200.0, "sloc": 160.0, "context": {}},
        {"loc": 300.0, "sloc": 240.0, "context": {}},
    ]
    res = add_repo_context(rows)
    assert len(res) == 3
    assert res[0]["n_repo_files"] == 3.0
    assert res[1]["loc_vs_repo_median"] == 1.0  # 200 is median
    assert res[2]["loc_vs_repo_median"] == 1.5  # 300 / 200


def test_project_type_detection_web():
    files = [
        {"path": "requirements.txt", "content": "fastapi>=0.100\nuvicorn>=0.20\n"},
        {"path": "app/main.py", "content": "from fastapi import FastAPI\napp = FastAPI()\n"},
    ]
    res = detect_project_type_from_files(files)
    assert res["project_type"] == "web"
    assert res["rule_based"] is True
    assert any("fastapi" in e for e in res["evidence"])


def test_project_type_detection_data_ml():
    files = [
        {"path": "requirements.txt", "content": "torch>=2.0\ntransformers\npandas\n"},
        {"path": "train.py", "content": "import torch\nimport pandas as pd\n"},
    ]
    res = detect_project_type_from_files(files)
    assert res["project_type"] == "data_ml"
    assert res["rule_based"] is True


def test_project_type_detection_game():
    files = [
        {"path": "requirements.txt", "content": "pygame>=2.5.0\n"},
        {"path": "game.py", "content": "import pygame\npygame.init()\n"},
    ]
    res = detect_project_type_from_files(files)
    assert res["project_type"] == "game"


def test_project_type_detection_cli():
    files = [
        {"path": "requirements.txt", "content": "click>=8.0\nrich>=12.0\n"},
        {"path": "cli.py", "content": "import click\nimport rich\n@click.command()\ndef main(): pass\n"},
    ]
    res = detect_project_type_from_files(files)
    assert res["project_type"] == "cli"


def test_project_type_fallback_threshold():
    # Test that < 15 repos falls back to general
    counts = {"web": 20, "game": 8, "cli": 12, "data_ml": 25}
    assert resolve_effective_type("web", counts) == "web"
    assert resolve_effective_type("data_ml", counts) == "data_ml"
    assert resolve_effective_type("game", counts) == "general"  # 8 < 15
    assert resolve_effective_type("cli", counts) == "general"   # 12 < 15
    assert resolve_effective_type("general", counts) == "general"
