"""Rule-based project type detection.

IMPORTANT: This detection is strictly RULE-BASED, NOT AI.
It inspects import statements and dependency configuration files
(requirements.txt, pyproject.toml, setup.py, Pipfile, setup.cfg)
to classify projects into:
  - web
  - data_ml
  - game
  - cli
  - library
  - general (fallback)

Any project type with fewer than 15 repositories in the dataset
must fall back to 'general' at scoring time.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path, PurePosixPath

PROJECT_TYPES = ["web", "data_ml", "game", "cli", "library", "general"]
MIN_REPOS_FOR_TYPE = 15

# Frameworks and packages defining each project type
TYPE_INDICATORS = {
    "game": {
        "deps": [
            "pygame", "pygame-ce", "arcade", "panda3d", "godot", "ursina",
            "pyglet", "raylib", "moderngl", "cocos2d"
        ],
        "imports": ["pygame", "arcade", "panda3d", "ursina", "pyglet", "raylib", "moderngl"],
    },
    "web": {
        "deps": [
            "fastapi", "flask", "django", "tornado", "sanic", "aiohttp",
            "starlette", "falcon", "bottle", "pyramid", "uvicorn", "gunicorn",
            "dash", "streamlit", "cherrypy", "celery", "djangorestframework",
        ],
        "imports": [
            "fastapi", "flask", "django", "tornado", "sanic", "aiohttp",
            "starlette", "falcon", "bottle", "pyramid", "streamlit", "dash",
        ],
    },
    "data_ml": {
        "deps": [
            "torch", "torchvision", "torchaudio", "tensorflow", "keras",
            "scikit-learn", "sklearn", "transformers", "huggingface-hub",
            "datasets", "xgboost", "lightgbm", "catboost", "optuna",
            "cv2", "opencv-python", "jax", "spacy", "nltk", "polars",
            "pandas", "scipy", "numpy", "matplotlib", "seaborn", "statsmodels"
        ],
        "imports": [
            "torch", "torchvision", "tensorflow", "keras", "sklearn",
            "transformers", "cv2", "jax", "spacy", "nltk", "polars",
            "pandas", "scipy", "numpy", "matplotlib", "seaborn",
        ],
    },
    "cli": {
        "deps": [
            "click", "typer", "argparse", "docopt", "fire", "rich",
            "prompt-toolkit", "prompt_toolkit", "blessed", "textual", "curses"
        ],
        "imports": ["click", "typer", "argparse", "docopt", "fire", "rich", "prompt_toolkit", "textual"],
    },
    "library": {
        "deps": ["setuptools", "wheel", "flit", "flit-core", "hatchling", "poetry-core", "twine"],
        "imports": ["setuptools", "pkg_resources"],
    },
}

DEPENDENCY_FILENAMES = {
    "requirements.txt", "pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "poetry.lock"
}


def _extract_file_imports(source: str) -> set[str]:
    """Extract top-level imported package names from python source."""
    modules: set[str] = set()
    try:
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    modules.add(alias.name.split(".")[0].lower())
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    modules.add(node.module.split(".")[0].lower())
    except Exception:
        # Fallback to regex if syntax error
        for m in re.finditer(r"^\s*(?:from|import)\s+([a-zA-Z0-9_]+)", source, re.MULTILINE):
            modules.add(m.group(1).lower())
    return modules


def _inspect_dep_text(content: str, filename: str) -> set[str]:
    """Extract dependency words and packages from text content of manifest files."""
    found: set[str] = set()
    content_lower = content.lower()
    for ptype, indicators in TYPE_INDICATORS.items():
        for dep in indicators["deps"]:
            pattern = r"(?:\b|_|-)" + re.escape(dep) + r"(?:\b|_|-|[=><~!~])"
            if re.search(pattern, content_lower):
                found.add(dep)
    return found


def detect_project_type_from_files(files: list[dict]) -> dict:
    """Detect project type from a list of files: [{'path': str, 'content': str}].

    Uses rule-based heuristics on dependencies and imports.
    Returns:
        {
            "project_type": str,
            "evidence": list[str],
            "scores": dict[str, float],
            "rule_based": True
        }
    """
    scores: dict[str, float] = {t: 0.0 for t in PROJECT_TYPES if t != "general"}
    evidence: list[str] = []

    # 1. Check dependency files
    dep_found: dict[str, set[str]] = {t: set() for t in scores}
    has_library_packaging = False

    for fl in files:
        p = PurePosixPath(fl["path"].replace("\\", "/"))
        name_lower = p.name.lower()
        if name_lower in DEPENDENCY_FILENAMES or name_lower.endswith(".txt") and "req" in name_lower:
            content = fl.get("content", "")
            if name_lower in ("setup.py", "pyproject.toml", "setup.cfg"):
                has_library_packaging = True
            for ptype, data in TYPE_INDICATORS.items():
                for dep in data["deps"]:
                    # Match dep package name as word or requirement specifier
                    pattern = r"(?:^|[\"\'\s,=\[;])" + re.escape(dep) + r"(?:[\"\'\s,=<=>~!]|\]|$)"
                    if re.search(pattern, content, re.IGNORECASE):
                        dep_found[ptype].add(dep)

    for ptype, deps in dep_found.items():
        if deps:
            # Dependency matches carry strong weight (3.0 per matching package)
            weight = len(deps) * 3.0
            scores[ptype] += weight
            evidence.append(f"dependency ({ptype}): {', '.join(sorted(deps))}")

    # 2. Check imports in python files
    import_counts: dict[str, dict[str, int]] = {t: {} for t in scores}
    total_py_files = 0

    for fl in files:
        p = PurePosixPath(fl["path"].replace("\\", "/"))
        if p.suffix == ".py":
            total_py_files += 1
            source = fl.get("content", "")
            mods = _extract_file_imports(source)
            for ptype, data in TYPE_INDICATORS.items():
                for mod in data["imports"]:
                    if mod in mods:
                        import_counts[ptype][mod] = import_counts[ptype].get(mod, 0) + 1

    for ptype, mods in import_counts.items():
        for mod, count in mods.items():
            # Import occurrences add weight proportional to spread
            score_add = 1.0 + min(count * 0.2, 4.0)
            scores[ptype] += score_add
            evidence.append(f"import ({ptype}): '{mod}' in {count} file(s)")

    # 3. Check library packaging heuristic
    if has_library_packaging:
        scores["library"] += 2.0
        evidence.append("packaging: setup.py / pyproject.toml present")

    # 4. Determine highest scoring type
    # Game and Web frameworks are very distinctive:
    best_type = "general"
    best_score = 0.0

    # Priority order if scores tie: game > web > data_ml > cli > library
    priority_order = ["game", "web", "data_ml", "cli", "library"]
    for t in priority_order:
        s = scores[t]
        if s > best_score and s >= 2.5:
            best_score = s
            best_type = t

    if best_score < 2.5:
        best_type = "general"
        if not evidence:
            evidence.append("no dominant framework or dependency found; defaulting to general")

    return {
        "project_type": best_type,
        "evidence": evidence,
        "scores": {k: round(v, 2) for k, v in scores.items()},
        "rule_based": True,
    }


def detect_repo_project_type(repo_dir: Path | str) -> dict:
    """Detect project type of a local repository folder."""
    repo_path = Path(repo_dir)
    files: list[dict] = []

    # Read dependency files and python files
    for p in repo_path.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(repo_path).as_posix()
        name_lower = p.name.lower()

        # Only read relevant files (dep files + py files up to a limit for speed)
        if name_lower in DEPENDENCY_FILENAMES or (p.suffix == ".py" and len(files) < 100):
            try:
                content = p.read_text(encoding="utf-8", errors="ignore")
                files.append({"path": rel, "content": content})
            except Exception:
                continue

    return detect_project_type_from_files(files)


def resolve_effective_type(detected_type: str, type_counts: dict[str, int] | None = None) -> str:
    """Apply the rule: any type with fewer than 15 repos falls back to 'general'."""
    if not type_counts or detected_type == "general":
        return "general"
    if type_counts.get(detected_type, 0) < MIN_REPOS_FOR_TYPE:
        return "general"
    return detected_type
