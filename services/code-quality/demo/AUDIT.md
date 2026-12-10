# Phase 5 Baseline Audit (`demo/AUDIT.md`)

| ID | Requirement | Status | Evidence | Plan |
|---|---|---|---|---|
| **A1** | One input: a repository link, no setup | Implemented | `demo/client/src/App.jsx` (`handleAnalyze`) | Keep + add example chips |
| **A2** | Metadata (description, branch, stars, forks, watchers, issues, license, topics, dates, size, flags, homepage) | Partial | `demo/server/src/github.js` (`projectInfo` has desc, stars, forks, license, topics) | Add watchers, created/updated/pushed dates, size, archived/fork, homepage |
| **A3** | Language mix with percentages | Missing | Not fetched in `github.js` | Fetch `/repos/:owner/:repo/languages` and compute % |
| **A4** | Contributors (login, avatar, commits) | Missing | Not fetched in `github.js` | Fetch `/repos/:owner/:repo/contributors` |
| **A5** | Commit activity (weekly commits for last year) | Missing | Not fetched in `github.js` | Fetch `/repos/:owner/:repo/stats/commit_activity` (handle HTTP 202) |
| **A6** | README content | Missing | Not fetched in `github.js` | Fetch `/repos/:owner/:repo/readme` |
| **A7** | Whole file tree (recursive, with truncation handling) | Partial | `github.js` slices to 500 | Return `treeTruncated` flag from GitHub `truncated` |
| **A8** | Analysis pinned to head commit SHA | Missing | Uses `defaultBranch` | Fetch branch head SHA, pin tree/raw fetches to SHA, return `commit_sha` |
| **A9** | Rate-limit handling, remaining quota shown | Partial | `github.js` throws on 403/429 | Capture `x-ratelimit-remaining` & `x-ratelimit-limit` on responses |
| **A10** | Each data section fails independently with clear message | Missing | Sequential throws | Use `Promise.allSettled` + per-section `section_errors` |
| **B1** | Five rubric categories (docs, testing, CI, health, security) | Missing | No rubric engine | Create `demo/server/src/rubric.js` |
| **B2** | Checks and weights in `demo/server/rubric.config.json` | Missing | No config file | Create `demo/server/rubric.config.json` |
| **B3** | Ten-point score `S = 10 * sum(w_c * r_c) / sum(w_c)` | Missing | No rubric score | Implement exact formula in `rubric.js` |
| **B4** | Every check returns `{id, category, status, points_earned, points_available, evidence, suggested_fix}` | Missing | No checks | Implement all checks in `rubric.js` |
| **B5** | Fully deterministic | Missing | No rubric engine | Pure deterministic evaluation |
| **B6** | Works on non-Python repos | Missing | `air_quality` shows `No .py` | Rubric runs on every repo regardless of language |
| **C1–C7** | Generative AI layer (explains only, frozen score, template fallback, invariance tests) | Missing | No `ai.js` | Create `demo/server/src/ai.js` + tests |
| **D1** | Author view (score, prioritised fixes, plain-language explanations) | Partial | `App.jsx` has Author Action Plan | Upgrade with rubric fixes (`points_lost * category_weight`) + AI/template |
| **D2** | Reviewer view (risk, weakest categories, hotspots, contributors, activity) | Partial | `App.jsx` has Reviewer Dashboard | Add rubric risk, contributors, commit activity, evidence |
| **D3** | Downloadable PDF report + page count verified | Missing | No PDF generator | Add `pdfkit` in `demo/server/src/pdf.js` + `GET /api/report/pdf` |
| **D4** | JSON download | Implemented | `App.jsx` (`downloadJSON`) | Keep in Report tab + header |
| **E1–E8** | Python 5-metric scoring, reviewer facts, A-D, norms, project_type, structure_warnings, skip report, monotonic style | Implemented | `app/scoring.py`, `app/main.py`, `tests/test_phase2.py` (41 passed), `docs/SCORING.md` | Keep as-is |
| **E9–E10** | Comment ratio & file length ranges (do not change; propose options) | Needs Decision | `docs/RESULTS.md` + Phase 4b stats | Ask user in final report |
| **E11** | PR mode (PR score, before/after, pr_facts, PR details) | Partial | `app/main.py` `/analyze/pr` works; `github.js` missing PR title/author/state/branches | Add PR metadata to `fetchPRData` |
| **E12** | Non-Python repos show Python-only note + rubric score | Missing | Shows `No .py` without rubric | Add rubric score + `"Code-level scoring currently supports Python only"` |
| **F1–F8** | Modern UI, File Tree, 6 Tabs, Charts, Dark/Light toggle, Skeletons, Accessibility, Tooltips | Partial | `App.jsx` has flat file list, no tabs, no charts, no light theme | Redesign `App.jsx` with 6 tabs, Recharts, collapsible File Tree, theme toggle |
| **G1–G4** | No tokens in frontend, tests, docs, no mock data | Implemented | `.gitignore`, `tests/`, `docs/` | Add JS tests for rubric, AI invariance, skip completeness |
