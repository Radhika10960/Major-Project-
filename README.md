# Code Quality Service (Python)

ML-assisted code-quality scoring for Python repos. Runs as a small FastAPI service.
Your JS backend fetches the repo files from GitHub and POSTs them here.

## 1. Setup
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest                                                # should pass
uvicorn app.main:app --reload --port 8000             # docs at http://localhost:8000/docs
```
It works immediately in **rule_based** mode. After training, it auto-switches to the ML model.

## 2. Build the dataset (Day 1-3)
```bash
export GITHUB_TOKEN=ghp_xxx                 # Windows: set GITHUB_TOKEN=ghp_xxx
python -m scripts.collect_repos --per-band 25      # ~125 repos across quality levels
python -m scripts.extract_dataset                  # -> data/processed/features.csv
python -m scripts.make_label_sheet --n 300         # -> data/labels/label_sheet.csv
```
Add your own and your classmates' college project repos into `data/repos/` too (with permission).

## 3. Label (Day 3-6)
Follow `docs/RUBRIC.md`. Two people fill `label_a` / `label_b` in the CSV.
Aim for 300 files from 40+ repos, with at least 60 rated by both people.

## 4. Train and test
```bash
python -m scripts.train
```
It prints rater agreement, and compares the rule baseline against Ridge, Random Forest and Gradient Boosting
using **repo-wise cross-validation**. Saves `models/quality_model.joblib`. Report these numbers honestly.

## 5. Check on a real project
```bash
python -m scripts.analyze_local path/to/some/project
```

## 6. Connect to your JS backend
```js
// Node 18+ (built-in fetch). files = [{ path, content }] from the GitHub contents/trees API
const res = await fetch("http://localhost:8000/analyze", {
  method: "POST",
  headers: { "Content-Type": "application/json", "x-api-key": process.env.QUALITY_API_KEY },
  body: JSON.stringify({ repo_name: "owner/repo", files }),
});
const quality = await res.json();   // quality.repo_score, quality.grade, quality.files[], quality.summary
```
Response: `repo_score` (0-100), `grade`, `model_used`, `summary`, and per-file `score`, `issues[]` (plain-language reasons), `metrics`.
Merge `quality.repo_score` into your final report next to the README / .gitignore / install checks.
Set `QUALITY_API_KEY` in both services so only your backend can call this one.

## 7. Deploy
`docker build -t quality-service . && docker run -p 8000:8000 -e QUALITY_API_KEY=secret quality-service`
(Render, Railway or any VPS work.) Commit `models/quality_model.joblib` or load it from storage.

## Layout
```
app/features.py    metrics extraction (size, comments, formatting, complexity, duplication ...)
app/scoring.py     rule-based scorer + ML wrapper + repo aggregation
app/main.py        FastAPI endpoints (/health, /analyze)
scripts/           collect -> extract -> label sheet -> train -> analyze_local
tests/             pytest suite
```
