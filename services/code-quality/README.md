# Code Quality Service (Python Microservice)

ML-assisted and rule-based code-quality scoring microservice for Python repositories and pull requests. Built with FastAPI.

---

## 1. Running the Python Service On Its Own

### Local Python Environment
```bash
# 1. Create and activate virtual environment
python -m venv .venv
# On Windows PowerShell:
.venv\Scripts\activate
# On Linux / macOS:
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the automated test suite (37 tests)
python -m pytest tests/ -v

# 4. Start the service
uvicorn app.main:app --port 8000
```

Once running:
- Health check: `http://localhost:8000/health`
- Interactive OpenAPI / Swagger documentation: `http://localhost:8000/docs`

---

## 2. API Endpoints

- `GET /health`: Returns service health status and active model (`rule_based+norms`).
- `POST /analyze`: Evaluates a whole repository from a list of `{ path, content }` objects. Returns `repo_score_percent`, `grade` (A–D), five scored metrics, per-file plain English feedback, and reviewer facts.
- `POST /analyze/pr`: Evaluates pull requests given changed files with status, additions, deletions, head content, and optional base content. Returns `pr_score_percent`, before/after deltas, and `pr_facts`.

For full request/response schemas and examples for backend integration, see [docs/INTEGRATION.md](docs/INTEGRATION.md) and [docs/HANDOFF.md](docs/HANDOFF.md).

---

## 3. Docker Deployment

```bash
# Build the Docker image
docker build -t code-quality-service .

# Run container (port 8000)
docker run -p 8000:8000 -e QUALITY_API_KEY=your_secret_token code-quality-service
```

---

## 4. Project Layout

```
app/
  features.py        Metrics extraction (LOC, comment ratio, duplication, PEP8 style, docstrings)
  scoring.py         5-metric scoring engine + norms evaluation + repo/PR aggregation
  project_type.py    Rule-based project classification (web, cli, library, data_ml, game, general)
  main.py            FastAPI microservice endpoints (/health, /analyze, /analyze/pr)
docs/
  HANDOFF.md         API contracts, field definitions, and schema details
  INTEGRATION.md     Step-by-step guide for JS/Node.js backend engineers
  RESULTS.md         Empirical norms evaluation and benchmark numbers
models/
  norms.joblib       Quantile GBM models and baseline percentile tables
tests/               Comprehensive pytest test suite
scripts/             Dataset collection, feature extraction, norms training, evaluation
```
