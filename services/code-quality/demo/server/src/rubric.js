import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CONFIG_PATH = path.resolve(__dirname, '../rubric.config.json');

export function loadRubricConfig() {
  return JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
}

export function maskSecret(val) {
  if (!val || typeof val !== 'string') return '***';
  const clean = val.trim();
  return clean.slice(0, 4) + '***';
}

const SECRET_PATTERNS = [
  { name: 'AWS Access Key', re: /AKIA[0-9A-Z]{16}/g },
  { name: 'GitHub Token', re: /gh[pousr]_[A-Za-z0-9_]{20,}/g },
  { name: 'GitHub Fine-Grained Token', re: /github_pat_[A-Za-z0-9_]{20,}/g },
  { name: 'OpenAI Key', re: /sk-[A-Za-z0-9]{20,}/g },
  { name: 'Private Key Header', re: /-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----/g }
];

const SUSPICIOUS_FILE_RE = /(?:^|\/)(?:\.env(?:\.[^/]+)?|id_rsa|id_ed25519|.*\.pem|.*\.key|.*\.p12|credentials\.json|secrets\.json)$/i;

export function analyzeReadme(readmeText) {
  if (!readmeText || !readmeText.trim()) {
    return {
      present: false,
      title: false,
      description: false,
      install: false,
      usage: false,
      license: false,
      contributing: false,
      images: 0,
      badges: 0,
      code_blocks: 0,
      length: 0
    };
  }
  const lower = readmeText.toLowerCase();
  const lines = readmeText.split('\n');
  const hasTitle = /^#\s+\S+/m.test(readmeText);
  const nonHeadingLines = lines.filter(l => l.trim() && !l.trim().startsWith('#') && !l.trim().startsWith('![') && !l.trim().startsWith('[!['));
  const hasDescription = nonHeadingLines.some(l => l.trim().length >= 25);
  const hasInstall = /(?:install|setup|getting started|npm i|pip install|yarn add|docker build)/i.test(lower);
  const hasUsage = /(?:usage|example|how to use|quick start|run |demo|api)/i.test(lower);
  const hasLicense = /(?:license|mit |apache|gpl|bsd)/i.test(lower);
  const hasContributing = /(?:contribut|pull request|issue)/i.test(lower);
  const images = (readmeText.match(/!\[[^\]]*\]\([^)]+\)/g) || []).length;
  const badges = (readmeText.match(/!\[[^\]]*\]\(https?:\/\/img\.shields\.io[^)]+\)/g) || []).length;
  const codeBlocks = Math.floor((readmeText.match(/```/g) || []).length / 2);

  return {
    present: true,
    title: hasTitle,
    description: hasDescription,
    install: hasInstall,
    usage: hasUsage,
    license: hasLicense,
    contributing: hasContributing,
    images,
    badges,
    code_blocks: codeBlocks,
    length: readmeText.length
  };
}

export function scanSecrets(treeItems = [], textFiles = [], maxFiles = 25, maxBytes = 100000) {
  const suspiciousFiles = [];
  for (const item of treeItems) {
    if (SUSPICIOUS_FILE_RE.test(item.path) && !item.path.endsWith('.example') && !item.path.endsWith('.sample')) {
      suspiciousFiles.push(item.path);
    }
  }

  const secretMatches = [];
  let filesScanned = 0;
  for (const f of textFiles) {
    if (filesScanned >= maxFiles) break;
    if (!f.content || Buffer.byteLength(f.content, 'utf8') > maxBytes) continue;
    filesScanned++;
    for (const pat of SECRET_PATTERNS) {
      pat.re.lastIndex = 0;
      const m = pat.re.exec(f.content);
      if (m) {
        secretMatches.push({
          path: f.path,
          type: pat.name,
          masked: maskSecret(m[0])
        });
      }
    }
  }

  return { files_scanned: filesScanned, suspicious_files: suspiciousFiles, secret_matches: secretMatches };
}

export function evaluateRubric({
  projectInfo = {},
  fileTree = [],
  readmeText = '',
  ciRuns = null,
  contributors = [],
  scannedFiles = [],
  gitignoreContent = ''
}) {
  const config = loadRubricConfig();
  const thresholds = config.thresholds;
  const paths = fileTree.map(f => f.path);
  const lowerPaths = paths.map(p => p.toLowerCase());
  const readme = analyzeReadme(readmeText);
  const secrets = scanSecrets(fileTree, scannedFiles, thresholds.secret_scan_max_files, thresholds.secret_scan_max_bytes);

  const checks = [];
  const addCheck = (id, category, earned, available, evidence, suggested_fix) => {
    const status = earned >= available ? 'pass' : earned > 0 ? 'partial' : 'fail';
    checks.push({
      id,
      category,
      status,
      points_earned: earned,
      points_available: available,
      evidence,
      suggested_fix: status === 'pass' ? null : suggested_fix
    });
  };

  // --- 1. Documentation (25) ---
  addCheck('doc_readme_present', 'documentation', readme.present ? 5 : 0, 5,
    readme.present ? `README found (${readme.length} chars).` : 'No README file found.',
    'Add a README.md at the repository root.');
  addCheck('doc_what_it_is', 'documentation', (readme.title && readme.description) ? 4 : readme.description ? 2 : 0, 4,
    readme.title && readme.description ? 'README has title and project description.' : 'README lacks a clear title or project summary.',
    'Add a clear H1 title and 1-2 sentence summary of what the project does.');
  addCheck('doc_install', 'documentation', readme.install ? 6 : 0, 6,
    readme.install ? 'Installation/setup instructions detected in README.' : 'No installation instructions detected in README.',
    'Add an Installation or Setup section with exact commands.');
  addCheck('doc_usage', 'documentation', (readme.usage && readme.code_blocks > 0) ? 5 : readme.usage ? 3 : 0, 5,
    readme.usage ? `Usage section found (${readme.code_blocks} code block(s)).` : 'No usage examples found in README.',
    'Add a Usage section with runnable examples or screenshots.');
  const hasDescAndTopics = Boolean(projectInfo.description) && (projectInfo.topics?.length > 0);
  const hasDescOrTopics = Boolean(projectInfo.description) || (projectInfo.topics?.length > 0);
  addCheck('doc_repo_meta', 'documentation', hasDescAndTopics ? 3 : hasDescOrTopics ? 1.5 : 0, 3,
    `Description: ${projectInfo.description ? 'yes' : 'no'}, Topics: ${projectInfo.topics?.length || 0}.`,
    'Set a GitHub repository description and relevant topics.');
  const hasDocsOrMedia = readme.images > 0 || lowerPaths.some(p => p.startsWith('docs/') || p.includes('/docs/'));
  addCheck('doc_media_or_docs', 'documentation', hasDocsOrMedia ? 2 : 0, 2,
    hasDocsOrMedia ? `Found ${readme.images} image(s) or docs/ folder.` : 'No screenshots, diagrams, or docs/ folder found.',
    'Add a docs/ folder or screenshots/diagrams in README.');

  // --- 2. Testing (20) ---
  const testFiles = paths.filter(p => /(?:^|\/)(?:tests?|__tests__|spec)(?:\/|$)|(?:\.|_)(?:test|spec)\.[a-z0-9]+$/i.test(p));
  const sourceFiles = paths.filter(p => /\.(?:py|js|jsx|ts|tsx|java|go|rs|cpp|c|cs|rb|php)$/i.test(p) && !testFiles.includes(p));
  addCheck('test_files_exist', 'testing', testFiles.length > 0 ? 8 : 0, 8,
    testFiles.length > 0 ? `Found ${testFiles.length} test file(s).` : 'No test directory or test files found.',
    'Add a tests/ directory with unit or integration tests.');
  const hasTestConfig = lowerPaths.some(p =>
    p.endsWith('pytest.ini') || p.endsWith('jest.config.js') || p.endsWith('vitest.config.js') ||
    p.endsWith('package.json') || p.endsWith('pyproject.toml') || p.endsWith('tox.ini')
  );
  addCheck('test_framework_config', 'testing', hasTestConfig ? 6 : 0, 6,
    hasTestConfig ? 'Test framework/manifest config detected.' : 'No test framework config or package manifest found.',
    'Add pytest.ini, pyproject.toml, or package.json test script.');
  const ratio = sourceFiles.length > 0 ? testFiles.length / sourceFiles.length : (testFiles.length > 0 ? 1 : 0);
  addCheck('test_ratio', 'testing', ratio >= thresholds.test_to_source_ratio_min ? 6 : testFiles.length > 0 ? 3 : 0, 6,
    `Test-to-source ratio: ${(ratio * 100).toFixed(1)}% (${testFiles.length} test / ${sourceFiles.length} source; threshold >= ${thresholds.test_to_source_ratio_min * 100}% chosen by us).`,
    'Increase test coverage relative to source files.');

  // --- 3. Continuous Integration (15) ---
  const ciFiles = paths.filter(p =>
    p.startsWith('.github/workflows/') || p === '.gitlab-ci.yml' || p === 'Jenkinsfile' ||
    p === 'azure-pipelines.yml' || p.startsWith('.circleci/')
  );
  addCheck('ci_config_present', 'ci', ciFiles.length > 0 ? 8 : 0, 8,
    ciFiles.length > 0 ? `CI config found: ${ciFiles.join(', ')}.` : 'No CI workflow config found.',
    'Add a GitHub Actions workflow under .github/workflows/ci.yml.');
  const ciText = scannedFiles.filter(f => ciFiles.includes(f.path)).map(f => f.content || '').join('\n');
  const ciRunsTests = /(?:pytest|npm test|jest|vitest|go test|cargo test|mvn test|unittest)/i.test(ciText);
  addCheck('ci_runs_tests', 'ci', ciRunsTests ? 4 : 0, 4,
    ciRunsTests ? 'CI workflow invokes automated tests.' : 'No test command detected in CI workflow.',
    'Run your test suite in the CI pipeline.');
  const latestRunOk = ciRuns && ciRuns.conclusion === 'success';
  addCheck('ci_latest_run', 'ci', latestRunOk ? 3 : ciRuns ? 1 : 0, 3,
    ciRuns ? `Latest workflow run: ${ciRuns.status} (${ciRuns.conclusion || 'pending'}).` : 'No workflow run data available.',
    'Ensure the latest CI workflow run passes.');

  // --- 4. Repository Health (25) ---
  const hasLicense = Boolean(projectInfo.license) || lowerPaths.some(p => p === 'license' || p === 'license.md' || p === 'license.txt');
  addCheck('health_license', 'repository_health', hasLicense ? 5 : 0, 5,
    hasLicense ? `License: ${projectInfo.license || 'LICENSE file present'}.` : 'No license found.',
    'Add a LICENSE file (e.g. MIT or Apache-2.0).');
  const hasGitignore = lowerPaths.includes('.gitignore');
  addCheck('health_gitignore', 'repository_health', hasGitignore ? 4 : 0, 4,
    hasGitignore ? '.gitignore present.' : 'No .gitignore file found.',
    'Add a .gitignore tailored to your language/framework.');
  const pushedAt = projectInfo.pushedAt ? new Date(projectInfo.pushedAt) : null;
  const monthsAgo = pushedAt ? (Date.now() - pushedAt.getTime()) / (1000 * 60 * 60 * 24 * 30.44) : 999;
  addCheck('health_recent_push', 'repository_health', monthsAgo <= thresholds.pushed_within_months ? 4 : 0, 4,
    pushedAt ? `Last pushed ${monthsAgo.toFixed(1)} months ago.` : 'Push date unknown.',
    'Keep the repository actively maintained.');
  addCheck('health_contributors', 'repository_health', contributors.length > 1 ? 3 : contributors.length === 1 ? 1.5 : 0, 3,
    `${contributors.length} contributor(s) found.`,
    'Encourage collaborative commits or document maintainers.');
  const hasSubdirs = paths.some(p => p.includes('/'));
  addCheck('health_structure', 'repository_health', hasSubdirs ? 3 : 0, 3,
    hasSubdirs ? 'Project uses nested directory structure.' : 'All files are in the root directory.',
    'Organize source, tests, and docs into subdirectories.');
  const largeBinaries = fileTree.filter(f => f.size > thresholds.large_binary_bytes);
  addCheck('health_no_large_binaries', 'repository_health', largeBinaries.length === 0 ? 3 : 0, 3,
    largeBinaries.length === 0 ? 'No files > 5 MB committed.' : `Found ${largeBinaries.length} file(s) > 5 MB: ${largeBinaries.slice(0, 3).map(f => f.path).join(', ')}.`,
    'Remove large binaries from git history or use Git LFS.');
  const hasCommunity = lowerPaths.some(p => p.includes('contributing') || p.includes('.github/issue_template') || p.includes('pull_request_template'));
  addCheck('health_community', 'repository_health', hasCommunity ? 3 : 0, 3,
    hasCommunity ? 'CONTRIBUTING or issue/PR templates found.' : 'No CONTRIBUTING.md or issue/PR templates found.',
    'Add CONTRIBUTING.md or GitHub issue/PR templates.');

  // --- 5. Security (15) ---
  const noSecrets = secrets.suspicious_files.length === 0 && secrets.secret_matches.length === 0;
  addCheck('sec_no_secrets', 'security', noSecrets ? 8 : 0, 8,
    noSecrets ? `Scanned ${secrets.files_scanned} file(s); no committed secrets or key files found.` : `Suspicious files: ${secrets.suspicious_files.join(', ')}; matches: ${secrets.secret_matches.map(m => `${m.path} (${m.type}: ${m.masked})`).join(', ')}.`,
    'Remove committed .env/key files and rotate any exposed secrets.');
  const envIgnored = /(?:^|\n)\s*\.env\b/m.test(gitignoreContent || '');
  addCheck('sec_env_ignored', 'security', envIgnored ? 3 : 0, 3,
    envIgnored ? '.env is ignored in .gitignore.' : '.env is not explicitly listed in .gitignore.',
    'Add .env to .gitignore.');
  const hasSecurityPolicy = lowerPaths.some(p => p.includes('security.md'));
  addCheck('sec_policy', 'security', hasSecurityPolicy ? 2 : 0, 2,
    hasSecurityPolicy ? 'SECURITY.md found.' : 'No SECURITY.md found.',
    'Add a SECURITY.md vulnerability reporting policy.');
  const hasManifest = lowerPaths.some(p => ['package.json', 'requirements.txt', 'pyproject.toml', 'go.mod', 'cargo.toml', 'pom.xml'].includes(p.split('/').pop()));
  const hasLock = lowerPaths.some(p => ['package-lock.json', 'yarn.lock', 'pnpm-lock.yaml', 'poetry.lock', 'pipfile.lock', 'go.sum', 'cargo.lock'].includes(p.split('/').pop()));
  addCheck('sec_deps_lock', 'security', (hasManifest && hasLock) ? 2 : hasManifest ? 1 : 0, 2,
    `Manifest: ${hasManifest ? 'yes' : 'no'}, Lockfile: ${hasLock ? 'yes' : 'no'}.`,
    'Commit both a dependency manifest and a lockfile.');

  // Aggregate category scores
  const categories = {};
  for (const [catKey, catCfg] of Object.entries(config.categories)) {
    const catChecks = checks.filter(c => c.category === catKey);
    const earned = catChecks.reduce((s, c) => s + c.points_earned, 0);
    const available = catChecks.reduce((s, c) => s + c.points_available, 0);
    const ratioCat = available > 0 ? earned / available : 0;
    categories[catKey] = {
      label: catCfg.label,
      weight: catCfg.weight,
      points_earned: Number(earned.toFixed(2)),
      points_available: Number(available.toFixed(2)),
      ratio: Number(ratioCat.toFixed(4))
    };
  }

  const totalWeight = Object.values(categories).reduce((s, c) => s + c.weight, 0);
  const weightedSum = Object.values(categories).reduce((s, c) => s + c.weight * c.ratio, 0);
  const scoreOutOf10 = totalWeight > 0 ? Number((10 * weightedSum / totalWeight).toFixed(2)) : 0;

  return {
    score_out_of_10: scoreOutOf10,
    categories,
    checks,
    readme_analysis: readme,
    secret_scan: secrets,
    thresholds_note: 'Rubric weights and thresholds are chosen by us, not learned from data.'
  };
}
