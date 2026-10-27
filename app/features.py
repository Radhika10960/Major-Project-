"""Feature extraction for Python source files (no ML here, pure measurement).

Clearly separates:
1. Five scored metrics (file length, comment ratio, duplicate ratio, style violations, docstring coverage)
2. Reviewer-only facts (functions/classes, func lengths, complexity, nesting, MI, unused imports, TODOs, bare excepts, syntax errors)
3. Context features (n_repo_files, is_test_file, is_init_file, is_script, folder_depth, repo LOC context)
"""
from __future__ import annotations

import ast
import hashlib
import io
import math
import re
import statistics
import tokenize
from pathlib import PurePosixPath

import pycodestyle
from radon.complexity import cc_visit
from radon.metrics import mi_visit

# The 5 Scored Metrics (affect the repository score)
SCORED_METRICS = [
    "loc",
    "sloc",
    "comment_ratio",
    "duplicate_ratio",
    "style_per_100",
    "docstring_coverage",
]

# Reviewer-Only Facts (must NOT affect the score; informative facts for the reviewer)
REVIEWER_FACTS = [
    "n_functions",
    "n_classes",
    "avg_func_len",
    "max_func_len",
    "avg_complexity",
    "max_complexity",
    "max_nesting",
    "maintainability_index",
    "unused_imports",
    "todo_count",
    "bare_excepts",
    "syntax_errors",
]

# Structural / Contextual Features
CONTEXT_FEATURES = [
    "n_repo_files",
    "is_test_file",
    "is_init_file",
    "is_script",
    "folder_depth",
    "repo_total_loc_log",
    "loc_vs_repo_median",
]

# Informational / Legacy metrics kept for compatibility
ADDITIONAL_FACTS = [
    "blank_ratio",
    "long_line_ratio",
    "naming_violation_ratio",
    "has_module_docstring",
    "parse_error",  # alias for syntax_errors
]

# Complete flat list of all feature keys
FEATURE_NAMES = SCORED_METRICS + REVIEWER_FACTS + CONTEXT_FEATURES + ADDITIONAL_FACTS

EXCLUDED_DIRS = {
    "venv", ".venv", "env", "node_modules", "migrations", "__pycache__",
    "site-packages", "build", "dist", ".git", ".tox", "vendor", "third_party",
}
MAX_FILE_BYTES = 1_000_000
_NEST_NODES = (ast.If, ast.For, ast.While, ast.Try, ast.With, ast.AsyncFor, ast.AsyncWith)
_SNAKE = re.compile(r"^_*[a-z0-9_]+$")
_CAPS = re.compile(r"^_*[A-Z][A-Za-z0-9]*$")


def should_analyze(path: str, content: str | None = None) -> bool:
    """Skip vendored/generated/minified files so they don't distort scores."""
    p = PurePosixPath(path.replace("\\", "/"))
    if p.suffix != ".py" or any(part in EXCLUDED_DIRS for part in p.parts):
        return False
    if content is not None:
        if len(content.encode("utf-8", "ignore")) > MAX_FILE_BYTES:
            return False
        if not content.strip():
            return False
    return True


def is_test_file(path: str) -> float:
    """Return 1.0 if path looks like a test file or test directory, else 0.0."""
    p = PurePosixPath(path.replace("\\", "/"))
    parts = [part.lower() for part in p.parts]
    name = p.name.lower()
    if any(part in ("tests", "test", "testing") for part in parts):
        return 1.0
    if name.startswith("test_") or name.endswith("_test.py") or name == "test.py":
        return 1.0
    return 0.0


def is_init_file(path: str) -> float:
    """Return 1.0 if path is an __init__.py file, else 0.0."""
    p = PurePosixPath(path.replace("\\", "/"))
    return 1.0 if p.name == "__init__.py" else 0.0


def is_script(source: str, tree: ast.AST | None = None) -> float:
    """Return 1.0 if file has an `if __name__ == '__main__'` guard, else 0.0."""
    if re.search(r'''if\s+__name__\s*==\s*['"]__main__['"]''', source):
        return 1.0
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, ast.If) and isinstance(node.test, ast.Compare):
                left = node.test.left
                for op, comp in zip(node.test.ops, node.test.comparators):
                    if isinstance(op, ast.Eq):
                        if (isinstance(left, ast.Name) and left.id == "__name__" and
                            isinstance(comp, ast.Constant) and comp.value == "__main__"):
                            return 1.0
                        if (isinstance(comp, ast.Name) and comp.id == "__name__" and
                            isinstance(left, ast.Constant) and left.value == "__main__"):
                            return 1.0
    return 0.0


def folder_depth(path: str) -> float:
    """Return directory nesting depth of the file relative to repo root."""
    if not path:
        return 0.0
    p = PurePosixPath(path.replace("\\", "/"))
    return float(max(len(p.parts) - 1, 0))


def _comment_line_numbers(source: str) -> set[int]:
    lines: set[int] = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                lines.add(tok.start[0])
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    return lines


def _max_depth(node: ast.AST, depth: int = 0) -> int:
    best = depth
    for child in ast.iter_child_nodes(node):
        best = max(best, _max_depth(child, depth + 1 if isinstance(child, _NEST_NODES) else depth))
    return best


def _style_violations(lines: list[str]) -> int:
    style = pycodestyle.StyleGuide(quiet=True, max_line_length=100)
    checker = pycodestyle.Checker(filename="<memory>", lines=lines, options=style.options)
    return checker.check_all()


def _duplicate_ratio(lines: list[str], window: int = 4) -> float:
    norm = [l.strip() for l in lines if l.strip() and not l.strip().startswith("#")]
    if len(norm) < window * 2:
        return 0.0
    seen: dict[str, list[int]] = {}
    for i in range(len(norm) - window + 1):
        h = hashlib.md5("\n".join(norm[i:i + window]).encode()).hexdigest()
        seen.setdefault(h, []).append(i)
    dup = set()
    for idxs in seen.values():
        if len(idxs) > 1:
            for i in idxs:
                dup.update(range(i, i + window))
    return len(dup) / len(norm)


def _unused_imports(tree: ast.AST) -> int:
    imported: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            imported.update((a.asname or a.name).split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            imported.update(a.asname or a.name for a in n.names if a.name != "*")
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    return len([i for i in imported if i not in used])


def get_scored_metrics(f: dict) -> dict[str, float]:
    """Extract only the 5 metrics that determine quality scores."""
    return {k: round(float(f.get(k, 0.0)), 4) for k in SCORED_METRICS}


def get_reviewer_facts(f: dict) -> dict[str, float]:
    """Extract facts displayed for reviewer inspection that do not affect scores."""
    return {k: round(float(f.get(k, 0.0)), 4) for k in REVIEWER_FACTS}


def get_context_features(f: dict) -> dict[str, float]:
    """Extract context features."""
    return {k: round(float(f.get(k, 0.0)), 4) for k in CONTEXT_FEATURES}


def extract_file_features(source: str, rel_path: str = "") -> dict:
    """Return flat dict of numeric features for a single Python file,
    along with grouped subsets for scored metrics, reviewer facts, and context."""
    lines = source.splitlines()
    non_blank = [l for l in lines if l.strip()]
    loc = len(lines)
    comments = _comment_line_numbers(source)
    comment_only = sum(1 for l in non_blank if l.strip().startswith("#"))
    sloc = max(len(non_blank) - comment_only, 0)

    f = {k: 0.0 for k in FEATURE_NAMES}
    f.update(
        loc=float(loc),
        sloc=float(sloc),
        blank_ratio=(loc - len(non_blank)) / loc if loc else 0.0,
        comment_ratio=len(comments) / max(len(non_blank), 1),
        long_line_ratio=sum(1 for l in lines if len(l) > 100) / max(loc, 1),
        todo_count=float(len(re.findall(r"\b(TODO|FIXME|XXX|HACK)\b", source))),
        duplicate_ratio=_duplicate_ratio(lines),
        # Context features available at file level
        is_test_file=is_test_file(rel_path) if rel_path else 0.0,
        is_init_file=is_init_file(rel_path) if rel_path else 0.0,
        folder_depth=folder_depth(rel_path) if rel_path else 0.0,
        n_repo_files=1.0,
        loc_vs_repo_median=1.0,
        repo_total_loc_log=math.log1p(loc),
    )

    try:
        f["style_per_100"] = _style_violations([l + "\n" for l in lines]) / max(loc, 1) * 100.0
    except Exception:
        f["style_per_100"] = 0.0

    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        f["syntax_errors"] = 1.0
        f["parse_error"] = 1.0
        f["is_script"] = is_script(source, None)
        # Populate grouped views
        f["scored_metrics"] = get_scored_metrics(f)
        f["reviewer_facts"] = get_reviewer_facts(f)
        f["context"] = get_context_features(f)
        return f

    f["syntax_errors"] = 0.0
    f["parse_error"] = 0.0
    f["is_script"] = is_script(source, tree)

    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    defs = funcs + classes
    lens = [(n.end_lineno or n.lineno) - n.lineno + 1 for n in funcs]
    bad_names = sum(1 for n in funcs if not _SNAKE.match(n.name)) + \
        sum(1 for n in classes if not _CAPS.match(n.name))

    f.update(
        has_module_docstring=1.0 if ast.get_docstring(tree) else 0.0,
        docstring_coverage=(sum(1 for n in defs if ast.get_docstring(n)) / len(defs)) if defs else 1.0,
        n_functions=float(len(funcs)),
        n_classes=float(len(classes)),
        avg_func_len=float(statistics.mean(lens)) if lens else 0.0,
        max_func_len=float(max(lens)) if lens else 0.0,
        max_nesting=float(_max_depth(tree)),
        naming_violation_ratio=bad_names / len(defs) if defs else 0.0,
        unused_imports=float(_unused_imports(tree)),
        bare_excepts=float(sum(1 for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.type is None)),
    )
    try:
        cc = [b.complexity for b in cc_visit(source)]
        f["avg_complexity"] = float(statistics.mean(cc)) if cc else 0.0
        f["max_complexity"] = float(max(cc)) if cc else 0.0
        f["maintainability_index"] = float(mi_visit(source, multi=True))
    except Exception:
        f["maintainability_index"] = 100.0

    # Populate grouped views
    f["scored_metrics"] = get_scored_metrics(f)
    f["reviewer_facts"] = get_reviewer_facts(f)
    f["context"] = get_context_features(f)
    return f


def add_repo_context(rows: list[dict]) -> list[dict]:
    """Add project-relative context features across all files in a repository."""
    if not rows:
        return rows
    total_loc = sum(r["loc"] for r in rows)
    median_loc = statistics.median(r["loc"] for r in rows) if rows else 1.0
    n_files = float(len(rows))

    for r in rows:
        r["n_repo_files"] = n_files
        r["repo_total_loc_log"] = math.log1p(total_loc)
        r["loc_vs_repo_median"] = (r["loc"] / median_loc) if (len(rows) > 1 and median_loc > 0) else 1.0
        if "context" in r and isinstance(r["context"], dict):
            r["context"]["n_repo_files"] = n_files
            r["context"]["repo_total_loc_log"] = r["repo_total_loc_log"]
            r["context"]["loc_vs_repo_median"] = r["loc_vs_repo_median"]
    return rows
