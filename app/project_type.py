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

TIE-BREAK ORDER:
When multiple categories have evidence or scores tie, the priority is:
    game > web > data_ml > cli > library > general
Rationale:
  1. 'game' has highly specialized game-loop and multimedia architectures.
  2. 'web' indicates server-side network service architecture.
  3. 'data_ml' indicates data processing, numerical computation, or ML pipelines.
  4. 'cli' indicates terminal-driven commands and interactive consoles.
  5. 'library' indicates reusable modules meant for import by external packages.
  6. 'general' is the baseline fallback for general-purpose scripts or unclassified code.

REFERENCE SET FALLBACK:
Any project type with fewer than 15 repositories in the high-quality reference set
(repositories with 1000+ stars) falls back to 'general' at scoring time.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path, PurePosixPath

PROJECT_TYPES = ["web", "data_ml", "game", "cli", "library", "general"]
MIN_REPOS_FOR_TYPE = 15

# Tie-break priority order: game > web > data_ml > cli > library > general
TIE_BREAK_ORDER = ["game", "web", "data_ml", "cli", "library", "general"]

# Real evidence packages and frameworks for each category
TYPE_INDICATORS = {
    "game": {
        "deps": [
            "pygame", "pygame-ce", "arcade", "panda3d", "godot", "ursina",
            "pyglet", "raylib", "moderngl", "cocos2d", "pymunk", "tcod"
        ],
        "imports": [
            "pygame", "arcade", "panda3d", "ursina", "pyglet", "raylib",
            "moderngl", "cocos", "pymunk", "tcod"
        ],
    },
    "web": {
        "deps": [
            "fastapi", "flask", "django", "tornado", "sanic", "aiohttp",
            "starlette", "falcon", "bottle", "pyramid", "uvicorn", "gunicorn",
            "dash", "streamlit", "cherrypy", "celery", "djangorestframework",
            "channels", "websockets", "waitress", "werkzeug"
        ],
        "imports": [
            "fastapi", "flask", "django", "tornado", "sanic", "aiohttp",
            "starlette", "falcon", "bottle", "pyramid", "streamlit", "dash",
            "uvicorn", "gunicorn", "rest_framework", "channels", "werkzeug"
        ],
    },
    "data_ml": {
        "deps": [
            "torch", "torchvision", "torchaudio", "tensorflow", "keras",
            "scikit-learn", "sklearn", "transformers", "huggingface-hub",
            "datasets", "xgboost", "lightgbm", "catboost", "optuna",
            "cv2", "opencv-python", "jax", "spacy", "nltk", "polars",
            "pandas", "scipy", "numpy", "matplotlib", "seaborn", "statsmodels",
            "networkx", "scikit-image", "gym", "gymnasium"
        ],
        "imports": [
            "torch", "torchvision", "tensorflow", "keras", "sklearn",
            "transformers", "cv2", "jax", "spacy", "nltk", "polars",
            "pandas", "scipy", "numpy", "matplotlib", "seaborn", "statsmodels",
            "networkx", "skimage", "gym", "gymnasium"
        ],
    },
    "cli": {
        "deps": [
            "click", "typer", "argparse", "docopt", "fire", "rich",
            "prompt-toolkit", "prompt_toolkit", "blessed", "textual", "curses",
            "colorama", "blessings", "cement"
        ],
        "imports": [
            "click", "typer", "argparse", "docopt", "fire", "rich",
            "prompt_toolkit", "textual", "curses", "colorama"
        ],
    },
}

# Packaging tools are treated as a separate build signal, NOT library evidence.
PACKAGING_TOOLS = {
    "setuptools", "wheel", "hatchling", "poetry-core", "flit", "flit-core", "pbr", "twine", "build"
}

LIBRARY_KEYWORDS = {
    "library", "sdk", "client", "wrapper", "api client", "toolkit", "plugin",
    "extension", "driver", "parser", "serializer", "bindings"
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
        for m in re.finditer(r"^\s*(?:from|import)\s+([a-zA-Z0-9_]+)", source, re.MULTILINE):
            modules.add(m.group(1).lower())
    return modules


def detect_project_type_from_files(files: list[dict]) -> dict:
    """Detect project type from a list of files: [{'path': str, 'content': str}].

    Uses rule-based heuristics on dependencies, imports, and metadata.
    Packaging tools (setuptools, wheel, hatchling, etc.) are recorded as a packaging
    signal and NOT counted as library evidence.
    """
    scores: dict[str, float] = {t: 0.0 for t in PROJECT_TYPES if t != "general"}
    evidence: list[str] = []

    has_packaging = False
    packaging_tools_found: set[str] = set()
    library_signals: list[str] = []

    # 1. Inspect dependency and config files
    dep_found: dict[str, set[str]] = {t: set() for t in ["game", "web", "data_ml", "cli"]}

    for fl in files:
        p = PurePosixPath(fl["path"].replace("\\", "/"))
        name_lower = p.name.lower()
        content = fl.get("content", "")
        content_lower = content.lower()

        if name_lower in DEPENDENCY_FILENAMES or (name_lower.endswith(".txt") and "req" in name_lower):
            if name_lower in ("setup.py", "pyproject.toml", "setup.cfg", "flit.ini"):
                has_packaging = True

            # Check packaging tools (separate signal, NOT library points)
            for tool in PACKAGING_TOOLS:
                if re.search(r"(?:^|[\"\'\s,=\[;])" + re.escape(tool) + r"(?:[\"\'\s,=<=>~!]|\]|$)", content_lower):
                    packaging_tools_found.add(tool)

            # Check specific framework dependencies
            for ptype, data in TYPE_INDICATORS.items():
                for dep in data["deps"]:
                    pattern = r"(?:^|[\"\'\s,=\[;])" + re.escape(dep) + r"(?:[\"\'\s,=<=>~!]|\]|$)"
                    if re.search(pattern, content_lower):
                        dep_found[ptype].add(dep)

            # Check for real library signals in classifiers or description
            if "topic :: software development :: libraries" in content_lower:
                library_signals.append("classifier: Topic :: Software Development :: Libraries")
            for kw in LIBRARY_KEYWORDS:
                if f"description" in content_lower and kw in content_lower:
                    library_signals.append(f"metadata keyword: '{kw}'")
                    break

    for ptype, deps in dep_found.items():
        if deps:
            weight = len(deps) * 3.0
            scores[ptype] += weight
            evidence.append(f"dependency ({ptype}): {', '.join(sorted(deps))}")

    # 2. Inspect Python imports
    import_counts: dict[str, dict[str, int]] = {t: {} for t in ["game", "web", "data_ml", "cli"]}
    total_py_files = 0
    has_script_runner = False

    for fl in files:
        p = PurePosixPath(fl["path"].replace("\\", "/"))
        if p.suffix == ".py":
            total_py_files += 1
            source = fl.get("content", "")
            if 'if __name__ == "__main__"' in source or "if __name__ == '__main__'" in source:
                has_script_runner = True

            mods = _extract_file_imports(source)
            for ptype, data in TYPE_INDICATORS.items():
                for mod in data["imports"]:
                    if mod in mods:
                        import_counts[ptype][mod] = import_counts[ptype].get(mod, 0) + 1

    for ptype, mods in import_counts.items():
        for mod, count in mods.items():
            score_add = 1.0 + min(count * 0.25, 4.0)
            scores[ptype] += score_add
            evidence.append(f"import ({ptype}): '{mod}' in {count} file(s)")

    # 3. Evaluate real library evidence
    # A library is a reusable package: requires packaging AND explicit library signals/layout,
    # with absence of a dominant application framework.
    max_app_score = max(scores["game"], scores["web"], scores["data_ml"], scores["cli"])
    if library_signals:
        scores["library"] += len(library_signals) * 2.0
        evidence.extend([f"library signal: {s}" for s in library_signals])

    # If the repo has packaging, no application runner, no web/game/data_ml/cli frameworks,
    # and exports reusable modules (__init__.py present with functions/classes):
    if has_packaging and max_app_score == 0 and total_py_files >= 3:
        scores["library"] += 3.0
        evidence.append("reusable package layout without application entrypoint")

    if packaging_tools_found:
        evidence.append(f"packaging signal (not library evidence): {', '.join(sorted(packaging_tools_found))}")

    # 4. Determine highest scoring type using strict tie-break order:
    # game > web > data_ml > cli > library > general
    best_type = "general"
    best_score = 0.0

    for t in TIE_BREAK_ORDER:
        if t == "general":
            continue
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
        "tie_break_order": " > ".join(TIE_BREAK_ORDER),
    }


def detect_repo_project_type(repo_dir: Path | str) -> dict:
    """Detect project type of a local repository folder."""
    repo_path = Path(repo_dir)
    files: list[dict] = []

    for p in repo_path.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(repo_path).as_posix()
        name_lower = p.name.lower()

        # Read manifest/metadata files and python files
        if name_lower in DEPENDENCY_FILENAMES or (p.suffix == ".py" and len(files) < 120):
            try:
                content = p.read_text(encoding="utf-8", errors="ignore")
                files.append({"path": rel, "content": content})
            except Exception:
                continue

    return detect_project_type_from_files(files)


def resolve_effective_type(detected_type: str, reference_type_counts: dict[str, int] | None = None) -> str:
    """Apply the 15-repo minimum rule using counts from the high-quality reference set (1000+ stars).

    If the detected type has fewer than 15 repositories in the reference set,
    it falls back to 'general' at scoring time.
    """
    if not reference_type_counts or detected_type == "general":
        return "general"
    if reference_type_counts.get(detected_type, 0) < MIN_REPOS_FOR_TYPE:
        return "general"
    return detected_type
