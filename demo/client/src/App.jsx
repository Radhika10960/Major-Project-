import React, { useState, useEffect, useMemo } from 'react';
import {
  Search, CheckCircle2, AlertTriangle, FileCode, ChevronDown, ChevronRight,
  Download, Info, Wrench, Eye, Star, GitFork, Sun, Moon, FileText
} from 'lucide-react';
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip as RechartsTooltip,
  AreaChart, Area, CartesianGrid
} from 'recharts';
import FileTree from './FileTree.jsx';

const API_BASE = 'http://localhost:3001';
const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'rubric', label: 'Rubric' },
  { id: 'quality', label: 'Code Quality' },
  { id: 'files', label: 'Files' },
  { id: 'contributors', label: 'Contributors & Activity' },
  { id: 'report', label: 'Report' }
];

export default function App() {
  const [url, setUrl] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [activeTab, setActiveTab] = useState('overview');
  const [viewMode, setViewMode] = useState('author');
  const [theme, setTheme] = useState(() => localStorage.getItem('cq_theme') || 'dark');
  const [expandedFiles, setExpandedFiles] = useState({});
  const [expandedChecks, setExpandedChecks] = useState({});
  const [pdfLoading, setPdfLoading] = useState(false);

  useEffect(() => {
    document.body.className = theme === 'light' ? 'light' : '';
    localStorage.setItem('cq_theme', theme);
  }, [theme]);

  const analyzeUrl = async (targetUrl) => {
    const clean = (targetUrl ?? url).trim();
    if (!clean) return;
    setUrl(clean);
    setLoading(true);
    setError(null);
    setResult(null);
    setExpandedFiles({});
    setExpandedChecks({});

    const endpoint = clean.includes('/pull/') ? '/api/pr' : '/api/repo';
    try {
      const res = await fetch(`${API_BASE}${endpoint}?url=${encodeURIComponent(clean)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `Server responded with ${res.status}`);
      setResult(data);
      setActiveTab('overview');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const downloadJSON = () => {
    if (!result) return;
    const blob = new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' });
    const blobUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = `code-quality-${(result.repo_name || 'report').replace('/', '_')}.json`;
    a.click();
    URL.revokeObjectURL(blobUrl);
  };

  const downloadPDF = async () => {
    if (!result) return;
    setPdfLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/report/pdf`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(result)
      });
      if (!res.ok) throw new Error('PDF generation failed');
      const blob = await res.blob();
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = blobUrl;
      a.download = `quality-report-${(result.repo_name || 'report').replace('/', '_')}.pdf`;
      a.click();
      URL.revokeObjectURL(blobUrl);
    } catch (err) {
      setError(err.message);
    } finally {
      setPdfLoading(false);
    }
  };

  const scorePercent = result ? (result.repo_score_percent ?? result.pr_score_percent) : null;
  const grade = result?.grade;
  const rubric = result?.rubric;
  const explanations = result?.explanations;

  const categoryChartData = useMemo(() => {
    if (!rubric?.categories) return [];
    return Object.values(rubric.categories).map(c => ({
      name: c.label,
      percent: Math.round(c.ratio * 100),
      weight: c.weight
    }));
  }, [rubric]);

  const totalCommits = useMemo(() => {
    return (result?.contributors || []).reduce((s, c) => s + (c.contributions || 0), 0);
  }, [result]);

  return (
    <div className="container">
      {/* Sticky Header */}
      <div className="sticky-nav">
        <div className="title-row" style={{ marginBottom: 0 }}>
          <h1>
            <FileCode size={24} color="#6366f1" />
            Code Quality Service
          </h1>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            <button
              type="button"
              className="secondary small-btn"
              onClick={() => setTheme(t => (t === 'dark' ? 'light' : 'dark'))}
              aria-label="Toggle dark or light theme"
            >
              {theme === 'dark' ? <Sun size={14} /> : <Moon size={14} />}
              {theme === 'dark' ? 'Light' : 'Dark'}
            </button>
            {result && (
              <div className="toggle-group">
                <button
                  type="button"
                  className={`toggle-btn ${viewMode === 'author' ? 'active' : ''}`}
                  onClick={() => setViewMode('author')}
                >
                  <Wrench size={13} style={{ display: 'inline', marginRight: '5px' }} />
                  Author
                </button>
                <button
                  type="button"
                  className={`toggle-btn ${viewMode === 'reviewer' ? 'active' : ''}`}
                  onClick={() => setViewMode('reviewer')}
                >
                  <Eye size={13} style={{ display: 'inline', marginRight: '5px' }} />
                  Reviewer
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Hero Search */}
      <div className="card">
        <form onSubmit={(e) => { e.preventDefault(); analyzeUrl(); }} className="input-group">
          <input
            type="text"
            aria-label="GitHub repository or PR URL"
            placeholder="Paste GitHub Repository or PR URL (e.g. https://github.com/Radhika10960/deep_learning_project-)"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            disabled={loading}
          />
          <button type="submit" disabled={loading || !url.trim()}>
            {loading ? <span className="spinner" /> : <Search size={16} />}
            {loading ? 'Analyzing...' : 'Analyze'}
          </button>
        </form>
        <div className="chip-row">
          <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>Examples:</span>
          <button type="button" className="chip-btn" onClick={() => analyzeUrl('https://github.com/Radhika10960/deep_learning_project-')}>
            Radhika10960/deep_learning_project- (Python)
          </button>
          <button type="button" className="chip-btn" onClick={() => analyzeUrl('https://github.com/bairwa25/air_quality')}>
            bairwa25/air_quality (Non-Python)
          </button>
        </div>
      </div>

      {/* Loading Skeleton */}
      {loading && (
        <div className="card" style={{ textAlign: 'center', padding: '36px' }}>
          <span className="spinner" style={{ width: '28px', height: '28px' }} />
          <p style={{ marginTop: '12px', color: 'var(--text-muted)' }}>
            Fetching repository tree, rubric checks, contributors, and running analysis...
          </p>
        </div>
      )}

      {error && (
        <div className="error-box">
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontWeight: 700 }}>
            <AlertTriangle size={18} /> Analysis Failed
          </div>
          <p>{error}</p>
        </div>
      )}

      {!loading && !result && !error && (
        <div className="card empty-state">
          <p style={{ color: 'var(--text-muted)', fontSize: '15px' }}>
            Enter any public GitHub repository or pull request URL above. Works for all languages (10-point weighted rubric) plus deep 5-metric code quality for Python.
          </p>
        </div>
      )}

      {result && (
        <div>
          {/* Repo Header Card */}
          <div className="card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '12px' }}>
              <div style={{ display: 'flex', gap: '14px', alignItems: 'center' }}>
                {result.project_info?.avatarUrl && (
                  <img src={result.project_info.avatarUrl} alt="Owner avatar" style={{ width: 48, height: 48, borderRadius: '10px' }} />
                )}
                <div>
                  <h2 style={{ fontSize: '20px' }}>
                    {result.repo_name} {result.pr_number ? `#PR ${result.pr_number}` : ''}
                  </h2>
                  {result.project_info?.description && (
                    <p style={{ fontSize: '13px', color: 'var(--text-muted)', marginTop: '3px' }}>{result.project_info.description}</p>
                  )}
                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap', marginTop: '8px' }}>
                    {result.project_info?.stars !== undefined && <span className="badge"><Star size={11} style={{ display: 'inline' }} /> {result.project_info.stars}</span>}
                    {result.project_info?.forks !== undefined && <span className="badge"><GitFork size={11} style={{ display: 'inline' }} /> {result.project_info.forks}</span>}
                    {result.project_info?.license && <span className="badge">{result.project_info.license}</span>}
                    {result.default_branch && <span className="badge">Branch: {result.default_branch}</span>}
                    {result.commit_sha && <span className="badge">SHA: {result.commit_sha.slice(0, 7)}</span>}
                    {result.rate_limit?.remaining !== null && result.rate_limit?.remaining !== undefined && (
                      <span className="badge">GitHub Quota: {result.rate_limit.remaining}/{result.rate_limit.limit}</span>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* Navigation Tabs */}
          <div className="tabs-bar" style={{ marginBottom: '18px' }} role="tablist">
            {TABS.map(t => (
              <button
                key={t.id}
                role="tab"
                aria-selected={activeTab === t.id}
                className={`tab-pill ${activeTab === t.id ? 'active' : ''}`}
                onClick={() => setActiveTab(t.id)}
              >
                {t.label}
              </button>
            ))}
          </div>

          {/* TAB 1: OVERVIEW */}
          {activeTab === 'overview' && (
            <div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '16px', marginBottom: '20px' }}>
                {/* Rubric 10-Point Score Card */}
                {rubric && (
                  <div className="card" title="The rubric checks that good practices are visible, not that the code is correct.">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                      <h3 style={{ fontSize: '15px' }}>Weighted Rubric Score</h3>
                      <span className="badge">{explanations?.source || 'Template (no AI)'}</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
                      <div className={`score-circle grade-${rubric.score_out_of_10 >= 8 ? 'A' : rubric.score_out_of_10 >= 6 ? 'B' : rubric.score_out_of_10 >= 4 ? 'C' : 'D'}`}>
                        {rubric.score_out_of_10}
                        <span className="grade-label">/ 10</span>
                      </div>
                      <p style={{ fontSize: '13px', color: 'var(--text-muted)' }}>
                        {explanations?.summary}
                        <br />
                        <em style={{ fontSize: '11px' }}>The rubric checks that good practices are visible, not that the code is correct.</em>
                      </p>
                    </div>
                  </div>
                )}

                {/* Code Quality Card (All Languages) */}
                <div className="card" title="5-metric code-level quality score (A-D) across all supported languages">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                    <h3 style={{ fontSize: '15px' }}>Code-Level Quality</h3>
                    <span className="badge">{result.model_used || 'rule_based+norms'}</span>
                  </div>
                  {scorePercent !== null && scorePercent !== undefined ? (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
                      <div className={`score-circle grade-${grade || 'D'}`}>
                        {scorePercent}%
                        <span className="grade-label">Grade {grade}</span>
                      </div>
                      <div style={{ fontSize: '13px', color: 'var(--text-muted)' }}>
                        <div>{result.files_analyzed} source file(s) scored</div>
                        {result.project_type && (
                          <div>Norms Type: <strong>{result.project_type}</strong> {result.project_type_fallback ? `(fallback from ${result.detected_project_type})` : ''}</div>
                        )}
                      </div>
                    </div>
                  ) : (
                    <div style={{ padding: '14px 0', color: '#f59e0b', fontSize: '13px' }}>
                      <Info size={15} style={{ display: 'inline', marginRight: '6px', verticalAlign: 'text-bottom' }} />
                      No scoreable source code files found in this repository.
                    </div>
                  )}
                </div>
              </div>

              {/* Category Bars + Language Mix */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: '16px', marginBottom: '20px' }}>
                {categoryChartData.length > 0 && (
                  <div className="card">
                    <h3 style={{ fontSize: '15px', marginBottom: '12px' }}>Rubric Category Breakdown (%)</h3>
                    <div style={{ width: '100%', height: 220 }}>
                      <ResponsiveContainer>
                        <BarChart data={categoryChartData} layout="vertical" margin={{ left: 20 }}>
                          <XAxis type="number" domain={[0, 100]} stroke="#94a3b8" />
                          <YAxis type="category" dataKey="name" width={130} stroke="#94a3b8" fontSize={12} />
                          <RechartsTooltip />
                          <Bar dataKey="percent" fill="#6366f1" radius={[0, 4, 4, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  </div>
                )}

                {result.languages?.length > 0 && (
                  <div className="card">
                    <h3 style={{ fontSize: '15px', marginBottom: '12px' }}>Language Mix</h3>
                    {result.languages.map(l => (
                      <div key={l.language} style={{ marginBottom: '10px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px', marginBottom: '4px' }}>
                          <span>{l.language}</span>
                          <strong>{l.percent}%</strong>
                        </div>
                        <div style={{ height: '8px', background: 'var(--bg-primary)', borderRadius: '4px', overflow: 'hidden' }}>
                          <div style={{ width: `${l.percent}%`, height: '100%', background: '#38bdf8' }} />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Author vs Reviewer Overview Block */}
              {viewMode === 'author' && explanations?.prioritised_fixes?.length > 0 && (
                <div className="card" style={{ borderLeft: '4px solid #6366f1' }}>
                  <h3 style={{ fontSize: '15px', marginBottom: '10px' }}>Author View — Top Prioritised Fixes ({explanations.source})</h3>
                  {explanations.prioritised_fixes.slice(0, 5).map(fix => (
                    <div key={fix.id} className="reason-tag" style={{ marginBottom: '8px' }}>
                      <strong>{fix.id}</strong> (priority {fix.priority_score}): {fix.explanation}
                    </div>
                  ))}
                </div>
              )}

              {viewMode === 'reviewer' && rubric && (
                <div className="card" style={{ borderLeft: '4px solid #f59e0b' }}>
                  <h3 style={{ fontSize: '15px', marginBottom: '10px' }}>Reviewer View — Risk & Weakest Categories</h3>
                  <div className="facts-grid">
                    {Object.entries(rubric.categories).sort((a, b) => a[1].ratio - b[1].ratio).map(([k, c]) => (
                      <div key={k} className="fact-item">
                        <span className="fact-label">{c.label} (w={c.weight})</span>
                        <strong>{c.points_earned}/{c.points_available} ({Math.round(c.ratio * 100)}%)</strong>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 2: RUBRIC */}
          {activeTab === 'rubric' && rubric && (
            <div className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
                <h3>Rubric Checks ({rubric.score_out_of_10}/10)</h3>
                <span className="badge">{rubric.thresholds_note}</span>
              </div>
              {rubric.checks.map(chk => {
                const open = expandedChecks[chk.id];
                return (
                  <div key={chk.id} className="file-item">
                    <div className="file-header" onClick={() => setExpandedChecks(p => ({ ...p, [chk.id]: !p[chk.id] }))}>
                      <div className="file-path">
                        {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                        <span>{chk.id}</span>
                        <span className="badge">{chk.category}</span>
                      </div>
                      <div className="file-badges">
                        <span className={`grade-label grade-${chk.status === 'pass' ? 'A' : chk.status === 'partial' ? 'C' : 'D'}`}>
                          {chk.status.toUpperCase()} ({chk.points_earned}/{chk.points_available})
                        </span>
                      </div>
                    </div>
                    {open && (
                      <div className="file-body">
                        <p><strong>Evidence:</strong> {chk.evidence}</p>
                        {chk.suggested_fix && <p style={{ marginTop: '6px', color: '#fca5a5' }}><strong>Fix:</strong> {chk.suggested_fix}</p>}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {/* TAB 3: CODE QUALITY */}
          {activeTab === 'quality' && (
            <div>
              {(!result.files || result.files.length === 0) ? (
                <div className="card">
                  <Info size={16} style={{ display: 'inline', marginRight: '6px' }} />
                  Code-level scoring currently supports Python only. No scoreable Python files were found.
                </div>
              ) : (
                result.files.map(file => {
                  const open = expandedFiles[file.path];
                  return (
                    <div key={file.path} className="file-item">
                      <div className="file-header" onClick={() => setExpandedFiles(p => ({ ...p, [file.path]: !p[file.path] }))}>
                        <div className="file-path">
                          {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                          {file.path} ({file.loc} lines)
                        </div>
                        <span className={`grade-label grade-${file.grade}`}>{file.score_percent}% ({file.grade})</span>
                      </div>
                      {open && (
                        <div className="file-body">
                          {file.reasons?.map((r, i) => <div key={i} className="reason-tag">{r}</div>)}
                          {file.structure_warnings?.length > 0 && (
                            <div style={{ marginTop: '10px' }}>
                              <strong style={{ color: '#f59e0b' }}>Structure Warnings (does not affect the score):</strong>
                              {file.structure_warnings.map((w, i) => <div key={i} className="warn-tag">{w}</div>)}
                            </div>
                          )}
                          {file.reviewer_facts && (
                            <div className="facts-grid">
                              <div className="fact-item"><span className="fact-label">Max Complexity</span><strong>{file.reviewer_facts.max_complexity}</strong></div>
                              <div className="fact-item"><span className="fact-label">Max Func Len</span><strong>{file.reviewer_facts.max_func_len}</strong></div>
                              <div className="fact-item"><span className="fact-label">Max Nesting</span><strong>{file.reviewer_facts.max_nesting}</strong></div>
                              <div className="fact-item"><span className="fact-label">Maintainability</span><strong>{file.reviewer_facts.maintainability_index}</strong></div>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          )}

          {/* TAB 4: FILES (TREE) */}
          {activeTab === 'files' && (
            <FileTree
              fileTree={result.file_tree || []}
              scoredFiles={result.files || []}
              skippedFiles={result.files_skipped || []}
              repoName={result.repo_name}
              branch={result.default_branch}
            />
          )}

          {/* TAB 5: CONTRIBUTORS & ACTIVITY */}
          {activeTab === 'contributors' && (
            <div>
              <div className="card" style={{ marginBottom: '16px' }}>
                <p style={{ fontSize: '12px', color: '#f59e0b', marginBottom: '12px' }}>
                  Disclaimer: commits and lines are not the same as value; bots and multiple emails distort the numbers.
                </p>
                <h3 style={{ fontSize: '15px', marginBottom: '10px' }}>Contributors ({result.contributors?.length || 0})</h3>
                {result.contributors?.map(c => {
                  const share = totalCommits > 0 ? ((c.contributions / totalCommits) * 100).toFixed(1) : 0;
                  return (
                    <div key={c.login} style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '8px' }}>
                      <img src={c.avatar_url} alt={c.login} style={{ width: 28, height: 28, borderRadius: '50%' }} />
                      <span style={{ width: 140, fontSize: '13px', fontWeight: 600 }}>{c.login}</span>
                      <div style={{ flex: 1, height: 8, background: 'var(--bg-primary)', borderRadius: 4, overflow: 'hidden' }}>
                        <div style={{ width: `${share}%`, height: '100%', background: '#10b981' }} />
                      </div>
                      <span style={{ fontSize: '12px', color: 'var(--text-muted)', width: 100, textAlign: 'right' }}>{c.contributions} ({share}%)</span>
                    </div>
                  );
                })}
              </div>

              <div className="card">
                <h3 style={{ fontSize: '15px', marginBottom: '10px' }}>Weekly Commit Activity (Last 52 Weeks)</h3>
                {result.section_errors?.commit_activity ? (
                  <p style={{ color: '#f59e0b', fontSize: '13px' }}>{result.section_errors.commit_activity}</p>
                ) : result.commit_activity?.length > 0 ? (
                  <div style={{ width: '100%', height: 220 }}>
                    <ResponsiveContainer>
                      <AreaChart data={result.commit_activity}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                        <XAxis dataKey="week" stroke="#94a3b8" fontSize={11} />
                        <YAxis stroke="#94a3b8" fontSize={11} />
                        <RechartsTooltip />
                        <Area type="monotone" dataKey="total" stroke="#6366f1" fill="rgba(99, 102, 241, 0.25)" />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                ) : (
                  <p style={{ color: 'var(--text-muted)', fontSize: '13px' }}>No commit activity data returned.</p>
                )}
              </div>
            </div>
          )}

          {/* TAB 6: REPORT */}
          {activeTab === 'report' && (
            <div className="card">
              <h3 style={{ fontSize: '16px', marginBottom: '12px' }}>Export Quality Report</h3>
              <p style={{ fontSize: '13px', color: 'var(--text-muted)', marginBottom: '16px' }}>
                Download the complete analysis for <strong>{result.repo_name}</strong> (commit <code>{result.commit_sha?.slice(0, 7)}</code>) as a formatted PDF or raw JSON.
              </p>
              <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap' }}>
                <button type="button" onClick={downloadPDF} disabled={pdfLoading}>
                  <FileText size={16} />
                  {pdfLoading ? 'Generating PDF...' : 'Download PDF Report'}
                </button>
                <button type="button" className="secondary" onClick={downloadJSON}>
                  <Download size={16} />
                  Download Raw JSON
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
