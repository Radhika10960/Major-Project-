import {
  MAX_REPO_FILES_CAP,
  evaluateSkipReason,
  isSupportedCodeFile
} from './utils.js';

const GITHUB_API_BASE = 'https://api.github.com';
const CACHE_TTL_MS = 10 * 60 * 1000; // 10 minutes
const repoCache = new Map();

export function clearRepoCache() {
  repoCache.clear();
}

async function githubFetch(endpoint, token) {
  const url = endpoint.startsWith('http') ? endpoint : `${GITHUB_API_BASE}${endpoint}`;
  const headers = {
    'Accept': 'application/vnd.github.v3+json',
    'User-Agent': 'CodeQuality-Demo-Backend'
  };
  if (token) headers['Authorization'] = `token ${token}`;

  const res = await globalThis.fetch(url, { headers });
  const rateLimit = {
    remaining: res.headers.get('x-ratelimit-remaining') ? Number(res.headers.get('x-ratelimit-remaining')) : null,
    limit: res.headers.get('x-ratelimit-limit') ? Number(res.headers.get('x-ratelimit-limit')) : null,
    reset: res.headers.get('x-ratelimit-reset') ? Number(res.headers.get('x-ratelimit-reset')) : null
  };

  if (res.status === 202) {
    const err = new Error('GitHub is still computing commit statistics (HTTP 202). Try again in a few seconds.');
    err.status = 202;
    err.rateLimit = rateLimit;
    throw err;
  }

  if (res.status === 403 || res.status === 429) {
    let msg = 'GitHub API rate limit reached.';
    if (rateLimit.remaining === 0 && rateLimit.reset) {
      msg += ` Resets at ${new Date(rateLimit.reset * 1000).toLocaleTimeString()}.`;
    }
    const err = new Error(msg);
    err.status = res.status;
    err.rateLimit = rateLimit;
    throw err;
  }

  if (res.status === 404) {
    const err = new Error('Resource not found on GitHub (repository or PR does not exist or is private)');
    err.status = 404;
    err.rateLimit = rateLimit;
    throw err;
  }

  if (!res.ok) {
    const text = await res.text();
    const err = new Error(`GitHub API error (${res.status}): ${text}`);
    err.status = res.status;
    err.rateLimit = rateLimit;
    throw err;
  }

  const data = await res.json();
  return { data, rateLimit };
}

async function fetchRawFile(url, token) {
  const headers = { 'User-Agent': 'CodeQuality-Demo-Backend' };
  if (token) headers['Authorization'] = `token ${token}`;
  const res = await globalThis.fetch(url, { headers });
  if (!res.ok) return null;
  return res.text();
}

export async function fetchRepoFiles(owner, repo, token) {
  const cacheKey = `${owner}/${repo}`.toLowerCase();
  const cached = repoCache.get(cacheKey);
  if (cached && Date.now() - cached.ts < CACHE_TTL_MS) {
    return cached.value;
  }

  // 1. Repo metadata
  const { data: repoData, rateLimit: metaRL } = await githubFetch(`/repos/${owner}/${repo}`, token);
  const defaultBranch = repoData.default_branch || 'main';
  let latestRateLimit = metaRL;

  // 2. Pin to head commit SHA
  const { data: branchData } = await githubFetch(`/repos/${owner}/${repo}/branches/${defaultBranch}`, token);
  const commitSha = branchData?.commit?.sha || defaultBranch;

  // 3. Parallel fetch of tree + languages + contributors + commit_activity + readme + ciRuns
  const sectionErrors = {};
  const [treeRes, langRes, contribRes, activityRes, readmeRes, runsRes] = await Promise.allSettled([
    githubFetch(`/repos/${owner}/${repo}/git/trees/${commitSha}?recursive=1`, token),
    githubFetch(`/repos/${owner}/${repo}/languages`, token),
    githubFetch(`/repos/${owner}/${repo}/contributors?per_page=30`, token),
    githubFetch(`/repos/${owner}/${repo}/stats/commit_activity`, token),
    githubFetch(`/repos/${owner}/${repo}/readme`, token),
    githubFetch(`/repos/${owner}/${repo}/actions/runs?per_page=1`, token)
  ]);

  if (treeRes.status === 'rejected') {
    throw treeRes.reason;
  }
  const treeData = treeRes.value.data;
  latestRateLimit = treeRes.value.rateLimit || latestRateLimit;

  let languages = [];
  if (langRes.status === 'fulfilled') {
    const langObj = langRes.value.data || {};
    const totalBytes = Object.values(langObj).reduce((s, v) => s + v, 0);
    languages = Object.entries(langObj)
      .map(([language, bytes]) => ({
        language,
        bytes,
        percent: totalBytes > 0 ? Number(((bytes / totalBytes) * 100).toFixed(1)) : 0
      }))
      .sort((a, b) => b.bytes - a.bytes);
  } else {
    sectionErrors.languages = langRes.reason?.message || 'Failed to load languages';
  }

  let contributors = [];
  if (contribRes.status === 'fulfilled' && Array.isArray(contribRes.value.data)) {
    contributors = contribRes.value.data.map(c => ({
      login: c.login,
      avatar_url: c.avatar_url,
      contributions: c.contributions
    }));
  } else if (contribRes.status === 'rejected') {
    sectionErrors.contributors = contribRes.reason?.message || 'Failed to load contributors';
  }

  let commitActivity = [];
  if (activityRes.status === 'fulfilled' && Array.isArray(activityRes.value.data)) {
    commitActivity = activityRes.value.data.map(w => ({
      week: new Date(w.week * 1000).toISOString().slice(0, 10),
      total: w.total
    }));
  } else if (activityRes.status === 'rejected') {
    sectionErrors.commit_activity = activityRes.reason?.message || 'Commit activity unavailable';
  }

  let readmeText = '';
  if (readmeRes.status === 'fulfilled' && readmeRes.value.data?.content) {
    readmeText = Buffer.from(readmeRes.value.data.content, 'base64').toString('utf8');
  } else if (readmeRes.status === 'rejected') {
    sectionErrors.readme = readmeRes.reason?.message || 'No README found';
  }

  let ciRuns = null;
  if (runsRes.status === 'fulfilled' && runsRes.value.data?.workflow_runs?.length > 0) {
    const run = runsRes.value.data.workflow_runs[0];
    ciRuns = { status: run.status, conclusion: run.conclusion, html_url: run.html_url };
  }

  const rawTree = (treeData.tree || []).filter(item => item.type === 'blob');
  const filesSkipped = [];
  const candidatePyFiles = [];
  const candidateDepFiles = [];
  const extraScanCandidates = [];

  const depFileNames = new Set(['requirements.txt', 'pyproject.toml', 'setup.py', 'setup.cfg', 'Pipfile']);

  for (const item of rawTree) {
    const path = item.path;
    const norm = path.replace(/\\/g, '/');
    const filename = norm.split('/').pop().toLowerCase();

    if (filename === '.gitignore' || path.startsWith('.github/workflows/')) {
      extraScanCandidates.push(item);
    }

    if (depFileNames.has(filename)) {
      candidateDepFiles.push(item);
      if (!isSupportedCodeFile(path)) {
        filesSkipped.push({ path, reason: 'not_code' });
        continue;
      }
    }

    if (!isSupportedCodeFile(path)) {
      filesSkipped.push({ path, reason: 'not_code' });
      continue;
    }

    const preReason = evaluateSkipReason(path, null, item.size || 0);
    if (preReason) {
      filesSkipped.push({ path, reason: preReason });
      continue;
    }

    candidatePyFiles.push(item);
  }

  let selectedPyFiles = candidatePyFiles;
  if (candidatePyFiles.length > MAX_REPO_FILES_CAP) {
    selectedPyFiles = candidatePyFiles.slice(0, MAX_REPO_FILES_CAP);
    for (const ex of candidatePyFiles.slice(MAX_REPO_FILES_CAP)) {
      filesSkipped.push({ path: ex.path, reason: 'capped_repo_limit' });
    }
  }

  const fetchItems = async (items) => {
    const results = [];
    const batchSize = 15;
    for (let i = 0; i < items.length; i += batchSize) {
      const batch = items.slice(i, i + batchSize);
      const resolved = await Promise.all(
        batch.map(async (item) => {
          const rawUrl = `https://raw.githubusercontent.com/${owner}/${repo}/${commitSha}/${item.path}`;
          const content = await fetchRawFile(rawUrl, token);
          return { item, content };
        })
      );
      results.push(...resolved);
    }
    return results;
  };

  const [downloadedPy, downloadedDeps, downloadedExtras] = await Promise.all([
    fetchItems(selectedPyFiles),
    fetchItems(candidateDepFiles),
    fetchItems(extraScanCandidates.slice(0, 10))
  ]);

  const filesToScore = [];
  const dependencyFiles = [];
  const scannedFiles = [];
  let gitignoreContent = '';

  for (const { item, content } of downloadedPy) {
    if (content === null) {
      filesSkipped.push({ path: item.path, reason: 'fetch_failed' });
      continue;
    }
    const postReason = evaluateSkipReason(item.path, content);
    if (postReason) {
      filesSkipped.push({ path: item.path, reason: postReason });
      continue;
    }
    filesToScore.push({ path: item.path, content });
    scannedFiles.push({ path: item.path, content });
  }

  for (const { item, content } of downloadedDeps) {
    if (content !== null) {
      dependencyFiles.push({ path: item.path, content });
      scannedFiles.push({ path: item.path, content });
    }
  }

  for (const { item, content } of downloadedExtras) {
    if (content !== null) {
      if (item.path.toLowerCase() === '.gitignore') gitignoreContent = content;
      scannedFiles.push({ path: item.path, content });
    }
  }

  const value = {
    repoName: `${owner}/${repo}`,
    defaultBranch,
    commitSha,
    treeTruncated: Boolean(treeData.truncated),
    totalFilesInTree: rawTree.length,
    rateLimit: latestRateLimit,
    sectionErrors,
    projectInfo: {
      description: repoData.description || null,
      primaryLanguage: repoData.language || null,
      avatarUrl: repoData.owner?.avatar_url || null,
      stars: repoData.stargazers_count ?? 0,
      forks: repoData.forks_count ?? 0,
      watchers: repoData.subscribers_count ?? repoData.watchers_count ?? 0,
      openIssues: repoData.open_issues_count ?? 0,
      license: repoData.license?.spdx_id || repoData.license?.name || null,
      topics: repoData.topics || [],
      createdAt: repoData.created_at || null,
      updatedAt: repoData.updated_at || null,
      pushedAt: repoData.pushed_at || null,
      sizeKb: repoData.size ?? 0,
      archived: Boolean(repoData.archived),
      fork: Boolean(repoData.fork),
      homepage: repoData.homepage || null,
      htmlUrl: repoData.html_url || `https://github.com/${owner}/${repo}`
    },
    languages,
    contributors,
    commitActivity,
    readmeText,
    ciRuns,
    gitignoreContent,
    scannedFiles,
    fileTree: rawTree.slice(0, 1000).map(item => ({
      path: item.path,
      size: item.size || 0
    })),
    filesToScore,
    dependencyFiles,
    filesSkipped
  };

  repoCache.set(cacheKey, { ts: Date.now(), value });
  return value;
}

export async function fetchPRData(owner, repo, prNumber, token) {
  const { data: prMeta } = await githubFetch(`/repos/${owner}/${repo}/pulls/${prNumber}`, token);
  const headSha = prMeta.head.sha;
  const baseSha = prMeta.base.sha;

  let page = 1;
  const changedFiles = [];
  while (page <= 3) {
    const { data: list } = await githubFetch(`/repos/${owner}/${repo}/pulls/${prNumber}/files?per_page=100&page=${page}`, token);
    if (!list || list.length === 0) break;
    changedFiles.push(...list);
    if (list.length < 100) break;
    page++;
  }

  const prFiles = await Promise.all(
    changedFiles.map(async (f) => {
      let headContent = null;
      let baseContent = null;
      const status = f.status === 'renamed' ? 'renamed' :
                     f.status === 'added' ? 'added' :
                     f.status === 'removed' ? 'removed' : 'modified';

      if (status !== 'removed' && isSupportedCodeFile(f.filename)) {
        headContent = await fetchRawFile(`https://raw.githubusercontent.com/${owner}/${repo}/${headSha}/${f.filename}`, token);
      }
      if (status === 'modified' && isSupportedCodeFile(f.filename)) {
        baseContent = await fetchRawFile(`https://raw.githubusercontent.com/${owner}/${repo}/${baseSha}/${f.filename}`, token);
      }
      return {
        path: f.filename,
        status,
        head_content: headContent,
        base_content: baseContent,
        additions: f.additions || 0,
        deletions: f.deletions || 0
      };
    })
  );

  const dependencyFiles = [];
  for (const dep of ['requirements.txt', 'pyproject.toml', 'setup.py']) {
    const content = await fetchRawFile(`https://raw.githubusercontent.com/${owner}/${repo}/${headSha}/${dep}`, token);
    if (content) dependencyFiles.push({ path: dep, content });
  }

  return {
    repoName: `${owner}/${repo}`,
    prNumber,
    headSha,
    baseSha,
    prDetails: {
      title: prMeta.title,
      author: prMeta.user?.login || null,
      author_avatar: prMeta.user?.avatar_url || null,
      state: prMeta.state,
      base_branch: prMeta.base?.ref || null,
      head_branch: prMeta.head?.ref || null,
      additions: prMeta.additions ?? 0,
      deletions: prMeta.deletions ?? 0
    },
    files: prFiles,
    dependencyFiles
  };
}
