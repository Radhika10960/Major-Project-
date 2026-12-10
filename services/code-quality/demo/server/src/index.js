import express from 'express';
import cors from 'cors';
import dotenv from 'dotenv';
import { parseGitHubUrl } from './utils.js';
import { fetchRepoFiles, fetchPRData } from './github.js';
import { evaluateRubric } from './rubric.js';
import { generateExplanations } from './ai.js';
import { buildPdfReport } from './pdf.js';

dotenv.config();

const app = express();
const PORT = process.env.PORT || 3001;
const PYTHON_SERVICE_URL = process.env.PYTHON_SERVICE_URL || 'http://127.0.0.1:8000';
const GITHUB_TOKEN = process.env.GITHUB_TOKEN || '';
const QUALITY_API_KEY = process.env.QUALITY_API_KEY || '';

const allowedOrigins = ['http://localhost:5173', 'http://127.0.0.1:5173'];
app.use(cors({
  origin: function (origin, callback) {
    if (!origin || allowedOrigins.includes(origin)) {
      callback(null, true);
    } else {
      callback(new Error('Not allowed by CORS'));
    }
  }
}));

app.use(express.json({ limit: '25mb' }));

app.get('/health', async (req, res) => {
  try {
    const pythonRes = await fetch(`${PYTHON_SERVICE_URL}/health`);
    const pyData = await pythonRes.json();
    res.json({
      status: 'ok',
      python_service: pyData,
      github_token_configured: Boolean(GITHUB_TOKEN),
      ai_configured: Boolean(process.env.AI_API_KEY)
    });
  } catch (err) {
    res.status(503).json({
      status: 'error',
      message: `Failed to reach Python service at ${PYTHON_SERVICE_URL}: ${err.message}`
    });
  }
});

app.get('/api/repo', async (req, res) => {
  const { url } = req.query;
  if (!url) {
    return res.status(400).json({ error: 'Query parameter "url" is required' });
  }

  let parsed;
  try {
    parsed = parseGitHubUrl(url);
    if (parsed.type !== 'repo') {
      return res.status(400).json({ error: 'Expected repository URL, but received PR URL' });
    }
  } catch (err) {
    return res.status(400).json({ error: err.message });
  }

  try {
    const repoInfo = await fetchRepoFiles(parsed.owner, parsed.repo, GITHUB_TOKEN);

    // 1. Deterministic weighted rubric (works for ANY language)
    const rubric = evaluateRubric({
      projectInfo: repoInfo.projectInfo,
      fileTree: repoInfo.fileTree,
      readmeText: repoInfo.readmeText,
      ciRuns: repoInfo.ciRuns,
      contributors: repoInfo.contributors,
      scannedFiles: repoInfo.scannedFiles,
      gitignoreContent: repoInfo.gitignoreContent
    });

    // 2. Frozen score -> AI / Template explanations (cannot alter rubric score)
    const explanations = await generateExplanations(rubric);

    const basePayload = {
      repo_name: repoInfo.repoName,
      default_branch: repoInfo.defaultBranch,
      commit_sha: repoInfo.commitSha,
      tree_truncated: repoInfo.treeTruncated,
      total_files_in_tree: repoInfo.totalFilesInTree,
      rate_limit: repoInfo.rateLimit,
      section_errors: repoInfo.sectionErrors,
      project_info: repoInfo.projectInfo,
      languages: repoInfo.languages,
      contributors: repoInfo.contributors,
      commit_activity: repoInfo.commitActivity,
      file_tree: repoInfo.fileTree,
      rubric,
      explanations
    };

    if (repoInfo.filesToScore.length === 0) {
      return res.json({
        ...basePayload,
        repo_score_percent: null,
        grade: null,
        model_used: 'none',
        files_analyzed: 0,
        files: [],
        files_unscored: [],
        files_skipped: repoInfo.filesSkipped,
        summary: {
          total_loc: 0,
          avg_comment_ratio: 0,
          avg_style_per_100: 0,
          files_needing_attention: []
        },
        message: 'Code-level scoring currently supports Python only'
      });
    }

    // 3. Call Python service /analyze
    const pyHeaders = { 'Content-Type': 'application/json' };
    if (QUALITY_API_KEY) pyHeaders['x-api-key'] = QUALITY_API_KEY;

    const pyRes = await fetch(`${PYTHON_SERVICE_URL}/analyze`, {
      method: 'POST',
      headers: pyHeaders,
      body: JSON.stringify({
        repo_name: repoInfo.repoName,
        files: repoInfo.filesToScore
      })
    });

    if (!pyRes.ok) {
      const errText = await pyRes.text();
      return res.status(pyRes.status).json({
        error: `Python service returned error (${pyRes.status}): ${errText}`
      });
    }

    const pyResult = await pyRes.json();
    const allSkipped = [
      ...repoInfo.filesSkipped,
      ...(pyResult.files_unscored || []).map(u => ({
        path: u.path,
        reason: u.reason || (u.unscored ? 'syntax_error' : 'unscored')
      }))
    ];

    res.json({
      ...basePayload,
      ...pyResult,
      files_skipped: allSkipped
    });
  } catch (err) {
    res.status(err.status || 500).json({ error: err.message });
  }
});

app.get('/api/pr', async (req, res) => {
  const { url } = req.query;
  if (!url) {
    return res.status(400).json({ error: 'Query parameter "url" is required' });
  }

  let parsed;
  try {
    parsed = parseGitHubUrl(url);
    if (parsed.type !== 'pr') {
      return res.status(400).json({ error: 'Expected Pull Request URL (e.g. https://github.com/owner/repo/pull/123)' });
    }
  } catch (err) {
    return res.status(400).json({ error: err.message });
  }

  try {
    const prData = await fetchPRData(parsed.owner, parsed.repo, parsed.prNumber, GITHUB_TOKEN);

    const pyHeaders = { 'Content-Type': 'application/json' };
    if (QUALITY_API_KEY) pyHeaders['x-api-key'] = QUALITY_API_KEY;

    const pyRes = await fetch(`${PYTHON_SERVICE_URL}/analyze/pr`, {
      method: 'POST',
      headers: pyHeaders,
      body: JSON.stringify({
        repo_name: prData.repoName,
        pr_number: prData.prNumber,
        repo_context: {
          n_repo_files: prData.files.length,
          dependency_files: prData.dependencyFiles
        },
        files: prData.files
      })
    });

    if (!pyRes.ok) {
      const errText = await pyRes.text();
      return res.status(pyRes.status).json({
        error: `Python service returned error (${pyRes.status}): ${errText}`
      });
    }

    const pyResult = await pyRes.json();
    res.json({
      ...pyResult,
      commit_sha: prData.headSha,
      pr_details: prData.prDetails
    });
  } catch (err) {
    res.status(err.status || 500).json({ error: err.message });
  }
});

app.post('/api/report/pdf', async (req, res) => {
  try {
    const pdfBuffer = await buildPdfReport(req.body || {});
    const safeName = (req.body?.repo_name || 'report').replace(/[^a-zA-Z0-9_-]/g, '_');
    res.setHeader('Content-Type', 'application/pdf');
    res.setHeader('Content-Disposition', `attachment; filename="quality-report-${safeName}.pdf"`);
    res.send(pdfBuffer);
  } catch (err) {
    res.status(500).json({ error: `Failed to generate PDF: ${err.message}` });
  }
});

app.use((req, res) => {
  res.status(404).json({ error: `Not found: ${req.method} ${req.path}` });
});

app.listen(PORT, () => {
  console.log(`Demo backend server listening on port ${PORT}`);
  console.log(`Python service target: ${PYTHON_SERVICE_URL}`);
});
