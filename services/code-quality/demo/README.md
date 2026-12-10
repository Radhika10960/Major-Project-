# Local Demo UI & Backend (Self-Contained in `demo/`)

This directory contains a self-contained local demonstration system for testing the Python Code Quality Service end-to-end on your machine:
- `demo/server`: Thin Node.js/Express proxy (Port 3001) that talks to GitHub REST API and forwards files to the Python service.
- `demo/client`: Vite + React UI (Port 5173) supporting live analysis of GitHub repositories and PRs.

---

## Startup Sequence (PowerShell on Windows)

To run the full stack locally, open three PowerShell terminal tabs in order:

### Terminal 1: Python Microservice (Port 8000)
```powershell
Set-Location c:\Users\hp\code-quality-ml\code-quality-ml
.venv\Scripts\activate
.venv\Scripts\uvicorn.exe app.main:app --port 8000
```
**Expected Output:**
```
INFO:     Started server process [...]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
```

### Terminal 2: Node.js Backend Server (Port 3001)
```powershell
Set-Location c:\Users\hp\code-quality-ml\code-quality-ml\demo\server
npm start
```
**Expected Output:**
```
Demo backend server listening on port 3001
Python service target: http://127.0.0.1:8000
```

### Terminal 3: React + Vite Frontend (Port 5173)
```powershell
Set-Location c:\Users\hp\code-quality-ml\code-quality-ml\demo\client
npx vite --port 5173
```
**Expected Output:**
```
  VITE v6.4.6  ready in 250 ms

  ➜  Local:   http://localhost:5173/
  ➜  Network: http://<your-ip>:5173/
```

Open [http://localhost:5173](http://localhost:5173) in your web browser. Paste any public GitHub repo URL (e.g. `https://github.com/bottlepy/bottle`) or PR URL (e.g. `https://github.com/bottlepy/bottle/pull/1449`) to analyze.
