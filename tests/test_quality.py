from fastapi.testclient import TestClient
from app.features import extract_file_features, should_analyze
from app.main import app

GOOD = '''"""Utilities."""


def add(a, b):
    """Add two numbers."""
    # simple helper
    return a + b
'''
BAD = "import os, sys\ndef BadName(x):\n  try:\n    if x:\n      for i in x:\n        if i:\n          while i:\n            i-=1\n  except:\n    pass\n" * 3
client = TestClient(app)


def test_features_good_vs_bad():
    g, b = extract_file_features(GOOD), extract_file_features(BAD)
    assert g["docstring_coverage"] == 1.0 and g["comment_ratio"] > 0
    assert b["bare_excepts"] > 0 and b["style_per_100"] > g["style_per_100"]


def test_syntax_error_flagged():
    assert extract_file_features("def (:")[  "parse_error"] == 1.0


def test_skip_rules():
    assert not should_analyze("node_modules/x.py", "x=1")
    assert not should_analyze("app/migrations/0001.py", "x=1")
    assert should_analyze("app/main.py", "x=1")


def test_api():
    r = client.post("/analyze", json={"repo_name": "demo", "files": [
        {"path": "good.py", "content": GOOD}, {"path": "bad.py", "content": BAD}]})
    assert r.status_code == 200
    data = r.json()
    assert data["files_analyzed"] == 2
    # Files sorted worst-first; bad.py should be first (lowest score_percent)
    assert data["files"][0]["path"] == "bad.py"
    assert data["files"][0]["score_percent"] < data["files"][1]["score_percent"]
    # No F grade anywhere
    assert data["grade"] in {"A", "B", "C", "D"}
    assert all(f["grade"] in {"A", "B", "C", "D"} for f in data["files"])


def test_health():
    assert client.get("/health").json()["status"] == "ok"
