"""FastAPI service. Your JS backend calls POST /analyze with the repo's files."""
import os

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .scoring import QualityScorer

app = FastAPI(title="Code Quality Service", version="1.0.0")
scorer = QualityScorer()
API_KEY = os.getenv("QUALITY_API_KEY")  # optional shared secret with the JS backend


def check_key(x_api_key: str | None = Header(default=None)):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


class FileIn(BaseModel):
    path: str
    content: str


class AnalyzeRequest(BaseModel):
    repo_name: str | None = None
    files: list[FileIn] = Field(min_length=1, max_length=500)


@app.get("/health")
def health():
    return {"status": "ok", "model_used": scorer.model_used}


@app.post("/analyze", dependencies=[Depends(check_key)])
def analyze(req: AnalyzeRequest):
    result = scorer.score_repo([f.model_dump() for f in req.files])
    result["repo_name"] = req.repo_name
    return result
