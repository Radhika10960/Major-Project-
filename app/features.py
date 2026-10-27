"""Feature extraction for Python source files (no ML here, pure measurement)."""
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

FEATURE_NAMES = [
    "loc", "sloc", "blank_ratio", "comment_ratio", "has_module_docstring",
    "docstring_coverage", "n_functions", "n_classes", "avg_func_len",
    "max_func_len", "avg_complexity", "max_complexity", "max_nesting",
    "maintainability_index", "style_per_100", "long_line_ratio",
    "naming_violation_ratio", "duplicate_ratio", "todo_count",
    "unused_imports", "bare_excepts", "parse_error",
    # project-relative features (added by add_repo_context)
    "repo_total_loc_log", "loc_vs_repo_median",
]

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


def extract_file_features(source: str) -> dict:
    """Return one flat dict of numeric features for a single Python file."""
    lines = source.splitlines()
    non_blank = [l for l in lines if l.strip()]
    loc = len(lines)
    comments = _comment_line_numbers(source)
    comment_only = sum(1 for l in non_blank if l.strip().startswith("#"))
    sloc = max(len(non_blank) - comment_only, 0)

    f = {k: 0.0 for k in FEATURE_NAMES}
    f.update(
        loc=loc, sloc=sloc,
        blank_ratio=(loc - len(non_blank)) / loc if loc else 0.0,
        comment_ratio=len(comments) / max(len(non_blank), 1),
        long_line_ratio=sum(1 for l in lines if len(l) > 100) / max(loc, 1),
        todo_count=len(re.findall(r"\b(TODO|FIXME|XXX|HACK)\b", source)),
        duplicate_ratio=_duplicate_ratio(lines),
    )
    try:
        f["style_per_100"] = _style_violations([l + "\n" for l in lines]) / max(loc, 1) * 100
    except Exception:
        f["style_per_100"] = 0.0

    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        f["parse_error"] = 1.0
        return f

    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    defs = funcs + classes
    lens = [(n.end_lineno or n.lineno) - n.lineno + 1 for n in funcs]
    bad_names = sum(1 for n in funcs if not _SNAKE.match(n.name)) + \
        sum(1 for n in classes if not _CAPS.match(n.name))

    f.update(
        has_module_docstring=1.0 if ast.get_docstring(tree) else 0.0,
        docstring_coverage=(sum(1 for n in defs if ast.get_docstring(n)) / len(defs)) if defs else 1.0,
        n_functions=len(funcs), n_classes=len(classes),
        avg_func_len=statistics.mean(lens) if lens else 0.0,
        max_func_len=max(lens) if lens else 0.0,
        max_nesting=_max_depth(tree),
        naming_violation_ratio=bad_names / len(defs) if defs else 0.0,
        unused_imports=_unused_imports(tree),
        bare_excepts=sum(1 for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.type is None),
    )
    try:
        cc = [b.complexity for b in cc_visit(source)]
        f["avg_complexity"] = statistics.mean(cc) if cc else 0.0
        f["max_complexity"] = max(cc) if cc else 0.0
        f["maintainability_index"] = mi_visit(source, multi=True)
    except Exception:
        f["maintainability_index"] = 100.0
    return f


def add_repo_context(rows: list[dict]) -> list[dict]:
    """Add project-relative features: a 400-line file means different things
    in a 500-line project and in a 50,000-line project."""
    if not rows:
        return rows
    total = sum(r["loc"] for r in rows)
    median = statistics.median(r["loc"] for r in rows) or 1
    for r in rows:
        r["repo_total_loc_log"] = math.log1p(total)
        r["loc_vs_repo_median"] = r["loc"] / median if len(rows) > 1 else 1.0
    return rows
