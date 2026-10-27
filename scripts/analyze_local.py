"""Quick check on a local folder:  python -m scripts.analyze_local path/to/project"""
import json, sys
from pathlib import Path
from app.scoring import QualityScorer

root = Path(sys.argv[1])
files = [{"path": p.relative_to(root).as_posix(), "content": p.read_text(encoding="utf-8", errors="ignore")}
         for p in root.rglob("*.py")]
res = QualityScorer().score_repo(files)
for f in res.pop("files"):
    print(f"{f['score']:>5}  {f['grade']}  {f['path']}")
print(json.dumps(res, indent=2))
